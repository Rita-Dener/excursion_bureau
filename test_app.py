"""Автоматизированные тесты ИС «Управление заявками на экскурсии» (версия v2.0)."""

import pytest

from app import app, db, init_db


@pytest.fixture(scope='module', autouse=True)
def ensure_db_ready():
    """Проверяет готовность структуры БД v2.0 перед запуском тестов."""
    init_db()


@pytest.fixture()
def client():
    """Создаёт тестовый HTTP-клиент Flask с отключённым CSRF для автотестов."""
    app.config['TESTING'] = True
    app.config['WTF_CSRF_ENABLED'] = False
    with app.test_client() as test_client:
        yield test_client


def _admin_headers():
    return {'X-API-Key': app.config['ADMIN_API_KEY']}


def _manager_headers():
    return {'X-API-Key': app.config['MANAGER_API_KEY']}


def _login_as_role(test_client, role_code):
    """Авторизует тестовый клиент под первой учётной записью указанной роли."""
    row = db(
        'SELECT u.id FROM users u JOIN roles r ON u.role_id = r.id '
        'WHERE r.code = %s ORDER BY u.id ASC LIMIT 1',
        (role_code,),
        one=True,
    )
    assert row is not None, f'В БД не найден пользователь с ролью {role_code}'
    with test_client.session_transaction() as sess:
        sess['_user_id'] = str(row['id'])
        sess['_fresh'] = True


def test_public_excursions_api(client):
    """T1: Публичный GET /api/excursions возвращает 200 OK и поле free_seats."""
    resp = client.get('/api/excursions')
    assert resp.status_code == 200
    data = resp.get_json()
    assert isinstance(data, list)
    assert len(data) >= 1
    assert 'free_seats' in data[0]


def test_api_unauthorized_without_key(client):
    """T2: Закрытые маршруты API без X-API-Key возвращают 401 Unauthorized."""
    resp_bookings = client.get('/api/bookings')
    assert resp_bookings.status_code == 401
    assert resp_bookings.get_json()['error'] == 'UNAUTHORIZED'

    resp_audit = client.get('/api/audit-logs')
    assert resp_audit.status_code == 401
    assert resp_audit.get_json()['error'] == 'UNAUTHORIZED'


def test_api_invalid_key_forbidden(client):
    """T3: Недействительный API-ключ отклоняется с кодом 403 Forbidden."""
    resp = client.get('/api/bookings', headers={'X-API-Key': 'wrong-key-123'})
    assert resp.status_code == 403
    assert resp.get_json()['error'] == 'FORBIDDEN'


def test_api_rbac_manager_permissions(client):
    """T4: Проверка RBAC в API — менеджер читает заявки, но получает 403 на админ-ресурсах."""
    resp_ok = client.get('/api/bookings', headers=_manager_headers())
    assert resp_ok.status_code == 200

    resp_audit = client.get('/api/audit-logs', headers=_manager_headers())
    assert resp_audit.status_code == 403
    assert resp_audit.get_json()['error'] == 'FORBIDDEN'

    resp_roles = client.get('/api/roles', headers=_manager_headers())
    assert resp_roles.status_code == 403

    resp_del = client.delete('/api/excursions/1', headers=_manager_headers())
    assert resp_del.status_code == 403


def test_api_admin_roles_and_audit_access(client):
    """T5: Администратор имеет доступ к новым маршрутам /api/roles и /api/audit-logs."""
    resp_roles = client.get('/api/roles', headers=_admin_headers())
    assert resp_roles.status_code == 200
    role_codes = {r['code'] for r in resp_roles.get_json()}
    assert {'admin', 'manager', 'client'}.issubset(role_codes)

    resp_audit = client.get('/api/audit-logs?limit=10', headers=_admin_headers())
    assert resp_audit.status_code == 200
    assert isinstance(resp_audit.get_json(), list)


def test_web_rbac_403_and_admin_audit_page(client):
    """T6: Проверка RBAC в веб-интерфейсе (403 для менеджера и клиента, 200 для админа)."""
    _login_as_role(client, 'manager')
    assert client.get('/admin/bookings').status_code == 200
    assert client.get('/admin/staff').status_code == 403
    assert client.get('/admin/audit').status_code == 403

    _login_as_role(client, 'client')
    assert client.get('/client/dashboard').status_code == 200
    assert client.get('/admin/bookings').status_code == 403

    _login_as_role(client, 'admin')
    assert client.get('/admin/audit').status_code == 200


def test_booking_lifecycle_history_and_terminal_block(client):
    """T7: Модуль № 4 — цепочка статусов, запись истории и запрет выхода из completed."""
    excursions = client.get('/api/excursions').get_json()
    exc_id = excursions[0]['id']

    create_resp = client.post(
        '/api/bookings',
        json={
            'excursion_id': exc_id,
            'last_name': 'Тестова',
            'name': 'Мария',
            'phone': '+7 (900) 111-22-33',
            'email': 'pytest.client@example.com',
            'seats_count': 1,
        },
    )
    assert create_resp.status_code == 201
    booking_id = create_resp.get_json()['id']

    try:
        # pending -> in_review -> confirmed -> completed
        for next_status, note in [
            ('in_review', 'Взята в работу автотестом'),
            ('confirmed', 'Подтверждена автотестом'),
            ('completed', 'Завершена автотестом'),
        ]:
            patch_resp = client.patch(
                f'/api/bookings/{booking_id}/status',
                headers=_manager_headers(),
                json={'status': next_status, 'comment': note},
            )
            assert patch_resp.status_code == 200
            assert patch_resp.get_json()['status'] == next_status

        # Проверяем историю переходов через GET /api/bookings/<id>/history
        hist_resp = client.get(
            f'/api/bookings/{booking_id}/history',
            headers=_manager_headers(),
        )
        assert hist_resp.status_code == 200
        hist_data = hist_resp.get_json()
        statuses = [item['new_status'] for item in hist_data['history']]
        assert statuses == ['pending', 'in_review', 'confirmed', 'completed']

        # Из терминального статуса completed переходы запрещены (409 Conflict)
        bad_resp = client.patch(
            f'/api/bookings/{booking_id}/status',
            headers=_admin_headers(),
            json={'status': 'cancelled'},
        )
        assert bad_resp.status_code == 409
        assert bad_resp.get_json()['error'] == 'INVALID_TRANSITION'
    finally:
        # Удаляем тестовую заявку, чтобы не засорять БД
        client.delete(f'/api/bookings/{booking_id}', headers=_admin_headers())


def test_booking_insufficient_seats_and_404_handlers(client):
    """T8: Проверка лимита свободных мест (409) и глобальных обработчиков 404 (веб и API)."""
    excursions = client.get('/api/excursions').get_json()
    exc_id = excursions[0]['id']

    resp_seats = client.post(
        '/api/bookings',
        json={
            'excursion_id': exc_id,
            'last_name': 'Тестова',
            'name': 'Мария',
            'phone': '+7 (900) 111-22-33',
            'email': 'pytest.overflow@example.com',
            'seats_count': 999,
        },
    )
    assert resp_seats.status_code == 409
    assert resp_seats.get_json()['error'] == 'INSUFFICIENT_SEATS'

    resp_api_404 = client.get('/api/excursions/999999')
    assert resp_api_404.status_code == 404
    assert resp_api_404.get_json()['error'] == 'NOT_FOUND'

    resp_web_404 = client.get('/nonexistent-route-check')
    assert resp_web_404.status_code == 404
    assert '404' in resp_web_404.get_data(as_text=True)
