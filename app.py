import os, sqlite3, json, urllib.request, urllib.error
from pathlib import Path
from flask import Flask, render_template, request, redirect, url_for, flash, g, abort

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'local-bookmate-demo')
app.config['DATABASE'] = os.environ.get('BOOKMATE_DB', str(Path(__file__).parent / 'data' / 'books.sqlite3'))
STATUSES = {'want':'Хочу прочитать', 'reading':'Читаю', 'done':'Прочитано'}

def db():
    if 'db' not in g:
        Path(app.config['DATABASE']).parent.mkdir(parents=True, exist_ok=True)
        g.db = sqlite3.connect(app.config['DATABASE'])
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA foreign_keys=ON')
        g.db.executescript('''CREATE TABLE IF NOT EXISTS books (id INTEGER PRIMARY KEY, title TEXT NOT NULL, author TEXT NOT NULL, status TEXT NOT NULL, rating INTEGER, notes TEXT NOT NULL DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP); CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE, role TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);''')
    return g.db

@app.teardown_appcontext
def close_db(error):
    conn = g.pop('db', None)
    if conn: conn.close()

def book_or_404(book_id):
    book = db().execute('SELECT * FROM books WHERE id=?',(book_id,)).fetchone()
    if not book: abort(404)
    return book

@app.route('/')
def index():
    status = request.args.get('status','')
    books = db().execute('SELECT * FROM books WHERE (? = \'\' OR status=?) ORDER BY id DESC',(status,status)).fetchall()
    counts = dict(db().execute('SELECT status, count(*) FROM books GROUP BY status').fetchall())
    return render_template('index.html', books=books, statuses=STATUSES, current=status, counts=counts)

@app.route('/books/new', methods=['GET','POST'])
@app.route('/books/<int:book_id>/edit', methods=['GET','POST'])
def edit_book(book_id=None):
    book = book_or_404(book_id) if book_id else None
    if request.method == 'POST':
        title=request.form.get('title','').strip(); author=request.form.get('author','').strip(); status=request.form.get('status',''); notes=request.form.get('notes','').strip(); rating=request.form.get('rating','')
        if not title or not author or len(title)>200 or len(author)>200 or len(notes)>5000 or status not in STATUSES or rating not in ('','1','2','3','4','5'):
            flash('Проверьте название, автора, статус и оценку. Название и автор — до 200 символов.','error')
            return render_template('form.html', book=request.form, statuses=STATUSES), 400
        values=(title,author,status,int(rating) if rating else None,notes)
        if book_id: db().execute('UPDATE books SET title=?,author=?,status=?,rating=?,notes=? WHERE id=?',(*values,book_id))
        else: db().execute('INSERT INTO books(title,author,status,rating,notes) VALUES(?,?,?,?,?)',values)
        db().commit(); flash('Книга сохранена.','success'); return redirect(url_for('index'))
    return render_template('form.html', book=book, statuses=STATUSES)

@app.post('/books/<int:book_id>/delete')
def delete(book_id):
    book_or_404(book_id); db().execute('DELETE FROM books WHERE id=?',(book_id,)); db().commit(); flash('Книга удалена.','success'); return redirect(url_for('index'))

def ask_model(prompt):
    base=os.environ.get('OLLAMA_URL','http://127.0.0.1:11434').rstrip('/')
    payload=json.dumps({'model':os.environ.get('OLLAMA_MODEL','qwen2.5:3b'),'prompt':prompt,'stream':False},ensure_ascii=False).encode()
    req=urllib.request.Request(base+'/api/generate',data=payload,headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=120) as response: result=json.load(response)
        answer=result.get('response','').strip()
        if not answer: raise ValueError('Пустой ответ модели')
        return answer
    except (OSError,ValueError,KeyError) as exc:
        app.logger.warning('Model unavailable: %s',type(exc).__name__)
        raise RuntimeError('Модель недоступна. Запустите Ollama и загрузите модель, указанную в настройках.') from exc

@app.route('/books/<int:book_id>',methods=['GET','POST'])
def detail(book_id):
    book=book_or_404(book_id)
    if request.method=='POST':
        question=request.form.get('question','').strip()
        if not question or len(question)>2000: flash('Введите вопрос длиной до 2000 символов.','error')
        else:
            try:
                recent=db().execute('SELECT role,content FROM messages WHERE book_id=? ORDER BY id DESC LIMIT 10',(book_id,)).fetchall()
                history='\n'.join(f'{"Читатель" if m["role"] == "user" else "Ассистент"}: {m["content"]}' for m in reversed(recent))
                answer=ask_model(f'Ты книжный собеседник. Отвечай по-русски, не выдумывай факты; если не уверен, скажи об этом. Книга: {book["title"]}, автор: {book["author"]}. Заметки читателя: {book["notes"]}. Предыдущий диалог:\n{history}\nВопрос: {question}')
                db().executemany('INSERT INTO messages(book_id,role,content) VALUES(?,?,?)',[(book_id,'user',question),(book_id,'assistant',answer)]); db().commit(); flash('Ответ готов.','success'); return redirect(url_for('detail',book_id=book_id))
            except RuntimeError as exc: flash(str(exc),'error')
    messages=db().execute('SELECT * FROM messages WHERE book_id=? ORDER BY id',(book_id,)).fetchall()
    return render_template('detail.html',book=book,messages=messages,statuses=STATUSES)

@app.route('/recommend',methods=['GET','POST'])
def recommend():
    answer=None
    if request.method=='POST':
        rows=db().execute('SELECT title,author,status,rating,notes FROM books ORDER BY id DESC LIMIT 30').fetchall()
        if not rows: flash('Сначала добавьте хотя бы одну книгу.','error')
        else:
            library='\n'.join(f'{r["title"]} — {r["author"]}; статус: {STATUSES[r["status"]]}; оценка: {r["rating"] or "нет"}; заметка: {r["notes"]}' for r in rows)
            try: answer=ask_model('Посоветуй три книги по вкусам читателя, кратко объясни выбор. Пиши по-русски и не выдумывай сведения. Библиотека:\n'+library)
            except RuntimeError as exc: flash(str(exc),'error')
    return render_template('recommend.html',answer=answer)

@app.get('/healthz')
def health():
    db().execute('SELECT 1'); return {'status':'ok'}

if __name__ == '__main__': app.run(host='127.0.0.1',port=8000)
