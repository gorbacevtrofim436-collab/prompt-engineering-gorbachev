import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
import app as module

@pytest.fixture
def client(tmp_path,monkeypatch):
    module.app.config.update(TESTING=True,DATABASE=str(tmp_path/'test.db'))
    with module.app.test_client() as client: yield client

def add(client,title='Мастер и Маргарита',status='want'):
    return client.post('/books/new',data={'title':title,'author':'Михаил Булгаков','status':status,'rating':'5','notes':'Интересная книга'})

def test_library_persists_and_filters(client):
    assert add(client).status_code==302
    assert add(client,'Другая','done').status_code==302
    assert 'Мастер и Маргарита' in client.get('/').text
    page=client.get('/?status=done').text
    assert 'Другая' in page and 'Мастер и Маргарита' not in page
    assert client.get('/healthz').json=={'status':'ok'}

def test_validation_and_edit(client):
    assert client.post('/books/new',data={'title':'','author':'A','status':'want'}).status_code==400
    add(client)
    assert client.post('/books/1/edit',data={'title':'Новое','author':'Автор','status':'reading','rating':'3','notes':'Заметка'}).status_code==302
    assert 'Заметка' in client.get('/books/1').text
    assert client.get('/books/999').status_code==404

def test_ai_history_and_delete(client,monkeypatch):
    add(client)
    monkeypatch.setattr(module,'ask_model',lambda prompt:'Ответ модели')
    assert client.post('/books/1',data={'question':'О чём книга?'}).status_code==302
    page=client.get('/books/1').text
    assert 'Ответ модели' in page and 'О чём книга?' in page
    assert 'Ответ модели' in client.post('/recommend').text
    client.post('/books/1/delete')
    assert client.get('/books/1').status_code==404
    with module.app.app_context(): assert module.db().execute('SELECT count(*) FROM messages').fetchone()[0]==0

def test_unavailable_model_keeps_library(client,monkeypatch):
    add(client)
    def fail(prompt): raise RuntimeError('Модель недоступна')
    monkeypatch.setattr(module,'ask_model',fail)
    response=client.post('/books/1',data={'question':'Привет'})
    assert 'Модель недоступна' in response.text
    assert 'Мастер и Маргарита' in client.get('/').text
    with module.app.app_context(): assert module.db().execute('SELECT count(*) FROM messages').fetchone()[0]==0

def test_recommend_needs_books(client):
    assert 'Сначала добавьте' in client.post('/recommend').text
