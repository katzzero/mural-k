def test_health(client):
    r = client.get('/health')
    assert r.status_code == 200
    assert b'OK' in r.data


def test_default_columns_created(client):
    r = client.get('/api/columns')
    assert r.status_code == 200
    cols = r.get_json()
    assert len(cols) == 3
    assert [c['title'] for c in cols] == ['A Fazer', 'Em Andamento', 'Concluído']


def test_column_crud(client):
    r = client.post('/api/columns', json={'title': 'Nova', 'radius': 8})
    assert r.status_code == 201
    col = r.get_json()
    assert col['title'] == 'Nova'
    assert col['radius'] == 8

    r = client.put(f"/api/columns/{col['id']}", json={'title': 'Renomeada', 'width': 320})
    assert r.status_code == 200
    assert r.get_json()['title'] == 'Renomeada'
    assert r.get_json()['width'] == 320

    r = client.delete(f"/api/columns/{col['id']}")
    assert r.status_code == 204

    cols = client.get('/api/columns').get_json()
    assert all(c['id'] != col['id'] for c in cols)


def test_card_crud_and_reorder(client):
    cols = client.get('/api/columns').get_json()
    col_id = cols[0]['id']
    col2 = cols[1]['id']

    r = client.post('/api/cards', json={'column_id': col_id, 'title': 'Tarefa 1'})
    assert r.status_code == 201
    card = r.get_json()
    assert card['column_id'] == col_id
    assert card['title'] == 'Tarefa 1'

    r = client.put(f"/api/cards/{card['id']}", json={'title': 'Tarefa 1b', 'done': 1, 'column_id': col2})
    assert r.status_code == 200
    updated = r.get_json()
    assert updated['title'] == 'Tarefa 1b'
    assert updated['done'] == 1
    assert updated['column_id'] == col2

    # reorder/move back
    r = client.post('/api/cards/reorder', json=[{'id': card['id'], 'column_id': col_id, 'order_index': 0}])
    assert r.status_code == 204
    cards = client.get(f'/api/columns/{col_id}/cards').get_json()
    assert any(c['id'] == card['id'] for c in cards)

    # invalid column_id -> 400 (FK integrity)
    r = client.put(f"/api/cards/{card['id']}", json={'column_id': 999999})
    assert r.status_code == 400


def test_todos_and_batch_endpoint(client):
    cols = client.get('/api/columns').get_json()
    card = client.post('/api/cards', json={'column_id': cols[0]['id'], 'title': 'Com todos'}).get_json()

    r = client.post('/api/todos', json={'card_id': card['id'], 'text': 'Item 1'})
    assert r.status_code == 201
    todo = r.get_json()
    assert todo['text'] == 'Item 1'
    assert todo['checked'] == 0

    r = client.put(f"/api/todos/{todo['id']}", json={'checked': 1})
    assert r.status_code == 200
    assert r.get_json()['checked'] == 1

    r = client.get('/api/todos')
    assert r.status_code == 200
    all_todos = r.get_json()
    assert any(t['id'] == todo['id'] for t in all_todos)

    r = client.get(f"/api/cards/{card['id']}/todos")
    assert r.status_code == 200
    assert len(r.get_json()) == 1

    r = client.delete(f"/api/todos/{todo['id']}")
    assert r.status_code == 204
    assert client.get(f"/api/cards/{card['id']}/todos").get_json() == []


def test_trash_restore_and_clear(client):
    cols = client.get('/api/columns').get_json()
    card = client.post('/api/cards', json={'column_id': cols[0]['id'], 'title': 'Lixo'}).get_json()

    r = client.delete(f"/api/cards/{card['id']}")
    assert r.status_code == 204

    trash = client.get('/api/cards/trash').get_json()
    assert any(c['id'] == card['id'] for c in trash)

    r = client.put(f"/api/cards/{card['id']}/restore")
    assert r.status_code == 204
    trash = client.get('/api/cards/trash').get_json()
    assert all(c['id'] != card['id'] for c in trash)

    # trash again then clear
    client.delete(f"/api/cards/{card['id']}")
    r = client.delete('/api/cards/trash/clear')
    assert r.status_code == 204
    assert client.get('/api/cards/trash').get_json() == []


def test_reset(client):
    cols = client.get('/api/columns').get_json()
    client.post('/api/cards', json={'column_id': cols[0]['id'], 'title': 'X'})
    r = client.post('/api/reset')
    assert r.status_code == 200
    cols2 = client.get('/api/columns').get_json()
    assert len(cols2) == 3
    assert client.get('/api/cards').get_json() == []


def test_validation_errors(client):
    # missing title
    r = client.post('/api/columns', json={'title': '   '})
    assert r.status_code == 400

    cols = client.get('/api/columns').get_json()
    # empty todo text
    card = client.post('/api/cards', json={'column_id': cols[0]['id'], 'title': 'T'}).get_json()
    r = client.post('/api/todos', json={'card_id': card['id'], 'text': '  '})
    assert r.status_code == 400

    # invalid done type
    r = client.put(f"/api/cards/{card['id']}", json={'done': 'nope'})
    assert r.status_code == 400

    # invalid json
    r = client.post('/api/cards', data='not json', content_type='application/json')
    assert r.status_code == 400

def test_export_import(client):
    cols = client.get('/api/columns').get_json()
    card = client.post('/api/cards', json={'column_id': cols[0]['id'], 'title': 'Export me'}).get_json()
    client.post('/api/todos', json={'card_id': card['id'], 'text': 'todo'})

    exported = client.get('/api/export').get_json()
    assert exported['version'] == 1
    assert len(exported['columns']) == 3
    assert any(c['title'] == 'Export me' for c in exported['cards'])
    assert any(t['text'] == 'todo' for t in exported['todos'])

    # mutate then import
    client.post('/api/reset')
    assert client.get('/api/cards').get_json() == []

    r = client.post('/api/import', json=exported)
    assert r.status_code == 200
    cards = client.get('/api/cards').get_json()
    assert any(c['title'] == 'Export me' for c in cards)
    todos = client.get('/api/todos').get_json()
    assert any(t['text'] == 'todo' for t in todos)

def test_card_tags(client):
    import json
    cols = client.get('/api/columns').get_json()
    r = client.post('/api/cards', json={'column_id': cols[0]['id'], 'title': 'Tagged', 'tags': ['t1', 't2']})
    assert r.status_code == 201
    card = r.get_json()
    assert json.loads(card['tags']) == ['t1', 't2']

    r = client.put(f"/api/cards/{card['id']}", json={'tags': ['t2']})
    assert r.status_code == 200
    assert json.loads(r.get_json()['tags']) == ['t2']

    exported = client.get('/api/export').get_json()
    assert any(json.loads(c.get('tags') or '[]') == ['t2'] for c in exported['cards'])

def test_archive_unarchive(client):
    cols = client.get('/api/columns').get_json()
    card = client.post('/api/cards', json={'column_id': cols[0]['id'], 'title': 'Archive me'}).get_json()

    r = client.put(f"/api/cards/{card['id']}/archive")
    assert r.status_code == 204

    cards = client.get('/api/cards').get_json()
    assert all(c['id'] != card['id'] for c in cards)
    archived = client.get('/api/cards/archived').get_json()
    assert any(c['id'] == card['id'] for c in archived)

    r = client.put(f"/api/cards/{card['id']}/unarchive")
    assert r.status_code == 204
    cards = client.get('/api/cards').get_json()
    assert any(c['id'] == card['id'] for c in cards)

def test_upload_and_attachment(client):
    import io, json
    data = {'file': (io.BytesIO(b'hello'), 'test.txt')}
    r = client.post('/api/upload', data=data, content_type='multipart/form-data')
    assert r.status_code == 201
    att = r.get_json()
    assert att['type'] == 'file'
    assert att['name'] == 'test.txt'
    assert att['url'].startswith('/api/uploads/')

    r2 = client.get(att['url'])
    assert r2.status_code == 200
    assert r2.data == b'hello'

    cols = client.get('/api/columns').get_json()
    card = client.post('/api/cards', json={'column_id': cols[0]['id'], 'title': 'With file', 'attachments': [att]}).get_json()
    assert json.loads(card['attachments'])[0]['name'] == 'test.txt'
