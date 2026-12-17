import os
import random
from datetime import datetime
from functools import wraps

import mysql.connector
from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from flask_login import (
    LoginManager,
    UserMixin,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from flask_wtf import CSRFProtect, FlaskForm
from flask_wtf.file import FileAllowed
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename
from wtforms import (
    FileField,
    FloatField,
    IntegerField,
    PasswordField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import DataRequired, EqualTo, Length, Optional

load_dotenv()

app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'dev-secret-key-change-me')
app.config['ADMIN_API_KEY'] = os.getenv('ADMIN_API_KEY', 'admin-secret-key-2026')
app.config['MANAGER_API_KEY'] = os.getenv('MANAGER_API_KEY', 'manager-secret-key-2026')
app.config['DB_HOST'] = os.getenv('DB_HOST', 'localhost')
app.config['DB_PORT'] = int(os.getenv('DB_PORT', '3307'))
app.config['DB_USER'] = os.getenv('DB_USER', 'root')
app.config['DB_PASSWORD'] = os.getenv('DB_PASSWORD', '')
app.config['DB_NAME'] = os.getenv('DB_NAME', 'excursion_bureau')
app.config['UPLOAD_FOLDER'] = os.path.join(app.root_path, 'static', 'uploads')

STATUS_LABELS = {
    'pending': 'Новая',
    'in_review': 'В работе',
    'confirmed': 'Подтверждена',
    'completed': 'Выполнена',
    'cancelled': 'Отменена',
}

ALLOWED_TRANSITIONS = {
    'pending': ['in_review', 'confirmed', 'cancelled'],
    'in_review': ['confirmed', 'cancelled'],
    'confirmed': ['completed', 'cancelled'],
    'completed': [],
    'cancelled': [],
}

login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Сначала выполните вход в систему'
login_manager.login_message_category = 'info'
csrf = CSRFProtect(app)


# ==================== РАБОТА С БАЗОЙ ДАННЫХ ====================


def db(sql, params=(), one=False):
    conn = mysql.connector.connect(
        host=app.config['DB_HOST'],
        user=app.config['DB_USER'],
        password=app.config['DB_PASSWORD'],
        database=app.config['DB_NAME'],
        port=app.config['DB_PORT'],
    )
    cursor = conn.cursor(dictionary=True)
    cursor.execute(sql, params)
    result = None
    if cursor.with_rows:
        result = cursor.fetchone() if one else cursor.fetchall()
    conn.commit()
    cursor.close()
    conn.close()
    return result


def get_role_by_code(code):
    return db('SELECT * FROM roles WHERE code = %s', (code,), one=True)


def get_client_ip():
    try:
        forwarded = request.headers.get('X-Forwarded-For', '')
        if forwarded:
            return forwarded.split(',')[0].strip()
        return request.remote_addr or '127.0.0.1'
    except RuntimeError:
        return '127.0.0.1'


def log_audit(action, entity_type=None, entity_id=None, details=None,
              user_id=None, user_login=None):
    try:
        if user_id is None and current_user.is_authenticated:
            user_id = int(current_user.id)
        if user_login is None and current_user.is_authenticated:
            user_login = current_user.login
        db(
            'INSERT INTO audit_logs '
            '(user_id, user_login, action, entity_type, entity_id, details, ip_address) '
            'VALUES (%s, %s, %s, %s, %s, %s, %s)',
            (user_id, user_login, action, entity_type, entity_id, details, get_client_ip()),
        )
    except Exception:
        pass


def record_status_history(booking_id, old_status, new_status, changed_by=None, comment=None):
    db(
        'INSERT INTO booking_status_history '
        '(booking_id, old_status, new_status, changed_by, comment) '
        'VALUES (%s, %s, %s, %s, %s)',
        (booking_id, old_status, new_status, changed_by, comment),
    )


# ==================== ПОЛЬЗОВАТЕЛЬ И RBAC ====================


class User(UserMixin):
    def __init__(self, row):
        self.id = str(row['id'])
        self.login = row['login']
        self.role_id = row['role_id']
        self.role = row['role_code']
        self.role_name = row['role_name']


@login_manager.user_loader
def load_user(user_id):
    row = db(
        'SELECT u.id, u.login, u.password_hash, u.role_id, u.created_at, '
        'r.code AS role_code, r.name AS role_name '
        'FROM users u '
        'JOIN roles r ON u.role_id = r.id '
        'WHERE u.id = %s',
        (user_id,),
        one=True,
    )
    if not row:
        return None
    return User(row)


def roles_required(*allowed_roles):
    """Декоратор проверки ролей RBAC для веб-маршрутов."""
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated:
                return login_manager.unauthorized()
            if current_user.role not in allowed_roles:
                log_audit(
                    'ACCESS_DENIED',
                    'route',
                    None,
                    f'Отказ в доступе к {request.path} для роли {current_user.role}',
                )
                abort(403)
            return view_func(*args, **kwargs)
        return wrapped
    return decorator


def resolve_api_actor():
    """Определяет роль и пользователя для REST API по X-API-Key или сессии."""
    api_key = request.headers.get('X-API-Key', '').strip()
    if api_key:
        if api_key == app.config['ADMIN_API_KEY']:
            role_code = 'admin'
        elif api_key == app.config['MANAGER_API_KEY']:
            role_code = 'manager'
        else:
            log_audit(
                'API_ACCESS_DENIED',
                'api',
                None,
                f'Недействительный X-API-Key при обращении к {request.path}',
            )
            return None, (
                jsonify({
                    'error': 'FORBIDDEN',
                    'message': 'Недействительный API-ключ',
                }),
                403,
            )

        actor = db(
            'SELECT u.id, u.login FROM users u '
            'JOIN roles r ON u.role_id = r.id '
            'WHERE r.code = %s ORDER BY u.id ASC LIMIT 1',
            (role_code,),
            one=True,
        )
        return {
            'role': role_code,
            'user_id': actor['id'] if actor else None,
            'login': actor['login'] if actor else f'api_{role_code}',
        }, None

    if current_user.is_authenticated:
        return {
            'role': current_user.role,
            'user_id': int(current_user.id),
            'login': current_user.login,
        }, None

    return None, (
        jsonify({
            'error': 'UNAUTHORIZED',
            'message': 'Требуется API-ключ в заголовке X-API-Key',
        }),
        401,
    )


def api_roles_required(*allowed_roles):
    """Декоратор проверки ролей RBAC для маршрутов REST API."""
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            actor, auth_err = resolve_api_actor()
            if auth_err:
                return auth_err
            if actor['role'] not in allowed_roles:
                log_audit(
                    'API_ACCESS_DENIED',
                    'api',
                    None,
                    f"Недостаточно прав роли {actor['role']} для {request.method} {request.path}",
                    user_id=actor['user_id'],
                    user_login=actor['login'],
                )
                return jsonify({
                    'error': 'FORBIDDEN',
                    'message': f"Недостаточно прав для роли '{actor['role']}'",
                }), 403
            g.api_actor = actor
            return view_func(*args, **kwargs)
        return wrapped
    return decorator


# ==================== БИЗНЕС-ЛОГИКА (МЕСТА И СТАТУСЫ) ====================


def get_free_seats(excursion_id):
    exc = db('SELECT capacity FROM excursions WHERE id = %s', (excursion_id,), one=True)
    if not exc:
        return 0
    taken_row = db(
        'SELECT COALESCE(SUM(seats_count), 0) AS taken '
        "FROM bookings WHERE excursion_id = %s AND status IN ('confirmed', 'completed')",
        (excursion_id,),
        one=True,
    )
    taken = int(taken_row['taken'] or 0)
    return max(0, int(exc['capacity']) - taken)


def change_booking_status_core(booking, new_status, actor_user_id, actor_role,
                               actor_login=None, comment=None):
    """Единая бизнес-логика переходов статусов заявок (Модуль № 4)."""
    if new_status not in STATUS_LABELS:
        return False, 400, 'INVALID_STATUS', 'Недопустимый статус заявки'

    old_status = booking['status']
    if new_status == old_status:
        return False, 400, 'SAME_STATUS', 'Заявка уже находится в указанном статусе'

    if actor_role == 'client':
        if not (old_status == 'pending' and new_status == 'cancelled'):
            return (
                False,
                403,
                'FORBIDDEN',
                'Клиент может отменить только собственную заявку в статусе «Новая»',
            )

    if new_status not in ALLOWED_TRANSITIONS.get(old_status, []):
        return (
            False,
            409,
            'INVALID_TRANSITION',
            f'Переход из статуса «{STATUS_LABELS.get(old_status, old_status)}» '
            f'в «{STATUS_LABELS.get(new_status, new_status)}» запрещён',
        )

    if new_status == 'confirmed' and old_status != 'confirmed':
        if get_free_seats(booking['excursion_id']) < int(booking['seats_count']):
            return False, 409, 'INSUFFICIENT_SEATS', 'Недостаточно свободных мест'

    if actor_role in ('admin', 'manager'):
        db(
            'UPDATE bookings SET status = %s, user_id = %s WHERE id = %s',
            (new_status, actor_user_id, booking['id']),
        )
    else:
        db('UPDATE bookings SET status = %s WHERE id = %s', (new_status, booking['id']))

    clean_comment = (comment or '').strip()[:255] or None
    record_status_history(booking['id'], old_status, new_status, actor_user_id, clean_comment)
    log_audit(
        'BOOKING_STATUS_CHANGE',
        'booking',
        booking['id'],
        f"Статус заявки {booking['booking_code']} изменён: {old_status} -> {new_status}",
        user_id=actor_user_id,
        user_login=actor_login,
    )
    return True, 200, None, 'Статус заявки обновлён'


def generate_unique_booking_code():
    for _ in range(20):
        code = f'BK-{random.randint(1000, 9999)}'
        exists = db('SELECT id FROM bookings WHERE booking_code = %s', (code,), one=True)
        if not exists:
            return code
    return f'BK-{random.randint(10000, 99999)}'


# ==================== ГЛОБАЛЬНЫЕ ОБРАБОТЧИКИ ОШИБОК ====================


@app.errorhandler(403)
def handle_403(error):
    if request.path.startswith('/api/'):
        return jsonify({
            'error': 'FORBIDDEN',
            'message': 'Доступ запрещён: недостаточно прав для выполнения операции',
            'status': 403,
        }), 403
    return render_template('errors/403.html'), 403


@app.errorhandler(404)
def handle_404(error):
    if request.path.startswith('/api/'):
        return jsonify({
            'error': 'NOT_FOUND',
            'message': 'Запрошенный ресурс не найден',
            'status': 404,
        }), 404
    return render_template('errors/404.html'), 404


@app.errorhandler(405)
def handle_405(error):
    if request.path.startswith('/api/'):
        return jsonify({
            'error': 'METHOD_NOT_ALLOWED',
            'message': 'HTTP-метод не поддерживается для данного маршрута',
            'status': 405,
        }), 405
    return render_template('errors/404.html'), 405


@app.errorhandler(500)
def handle_500(error):
    if request.path.startswith('/api/'):
        return jsonify({
            'error': 'INTERNAL_SERVER_ERROR',
            'message': 'Внутренняя ошибка сервера',
            'status': 500,
        }), 500
    return render_template('errors/500.html'), 500


# ==================== ФОРМЫ FLASK-WTF ====================


class LoginForm(FlaskForm):
    login = StringField('Логин', validators=[DataRequired()])
    password = PasswordField('Пароль', validators=[DataRequired()])
    submit = SubmitField('Войти')


class RegisterClientForm(FlaskForm):
    login = StringField('Логин', validators=[DataRequired(), Length(min=3, max=50)])
    last_name = StringField('Фамилия', validators=[DataRequired(), Length(min=2, max=150)])
    name = StringField('Имя', validators=[DataRequired(), Length(min=2, max=150)])
    patronymic = StringField('Отчество', validators=[Optional(), Length(max=150)])
    phone = StringField('Телефон', validators=[DataRequired(), Length(min=5, max=20)])
    email = StringField('Email', validators=[DataRequired(), Length(min=5, max=100)])
    password = PasswordField('Пароль', validators=[DataRequired(), Length(min=4, max=100)])
    repeat_password = PasswordField(
        'Повторите пароль',
        validators=[DataRequired(), EqualTo('password', message='Пароли не совпадают')],
    )
    submit = SubmitField('Зарегистрироваться')


class ClientProfileForm(FlaskForm):
    last_name = StringField('Фамилия', validators=[DataRequired(), Length(min=2, max=150)])
    name = StringField('Имя', validators=[DataRequired(), Length(min=2, max=150)])
    patronymic = StringField('Отчество', validators=[Optional(), Length(max=150)])
    phone = StringField('Телефон', validators=[DataRequired(), Length(min=5, max=20)])
    email = StringField('Email', validators=[DataRequired(), Length(min=5, max=100)])
    submit = SubmitField('Сохранить изменения')


class ChangePasswordForm(FlaskForm):
    old_password = PasswordField('Текущий пароль', validators=[DataRequired()])
    new_password = PasswordField('Новый пароль', validators=[DataRequired(), Length(min=4, max=100)])
    repeat_password = PasswordField(
        'Повторите новый пароль',
        validators=[DataRequired(), EqualTo('new_password', message='Новые пароли не совпадают')],
    )
    submit = SubmitField('Сменить пароль')


class ExcursionForm(FlaskForm):
    title = StringField('Название экскурсии', validators=[DataRequired(), Length(min=3, max=150)])
    date_time = StringField('Дата и время проведения', validators=[DataRequired()])
    duration_hours = FloatField('Продолжительность (ч)', validators=[DataRequired()])
    price = FloatField('Стоимость (₽)', validators=[DataRequired()])
    capacity = IntegerField('Вместимость группы', validators=[DataRequired()])
    image_url = FileField(
        'Изображение экскурсии',
        validators=[
            Optional(),
            FileAllowed(['jpg', 'jpeg', 'png', 'webp'], 'Разрешены JPG, JPEG, PNG и WEBP'),
        ],
    )
    description = TextAreaField('Описание', validators=[DataRequired(), Length(min=5, max=500)])
    submit = SubmitField('Сохранить')


class StaffForm(FlaskForm):
    login = StringField('Логин', validators=[DataRequired(), Length(min=3, max=50)])
    role_id = SelectField('Роль пользователя', coerce=int, validators=[DataRequired()])
    password = PasswordField('Пароль', validators=[Optional(), Length(min=3, max=100)])
    submit = SubmitField('Сохранить')


@app.route('/uploads/<path:filename>')
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)


# ==================== ПУБЛИЧНЫЕ МАРШРУТЫ ====================


@app.route('/')
def index():
    search = request.args.get('search', '').strip()
    sort = request.args.get('sort', 'date_asc')

    sql = 'SELECT * FROM excursions WHERE title LIKE %s'
    params = [f'%{search}%']

    if sort == 'price_asc':
        sql += ' ORDER BY price ASC'
    elif sort == 'price_desc':
        sql += ' ORDER BY price DESC'
    elif sort == 'date_desc':
        sql += ' ORDER BY date_time DESC'
    else:
        sql += ' ORDER BY date_time ASC'

    excursions = db(sql, tuple(params))
    return render_template('index.html', excursions=excursions, search=search, sort=sort)


@app.route('/excursions/<int:excursion_id>')
def excursion_detail(excursion_id):
    exc = db('SELECT * FROM excursions WHERE id = %s', (excursion_id,), one=True)
    if not exc:
        abort(404)
    exc['free_seats'] = get_free_seats(excursion_id)
    similar_excursions = db(
        'SELECT * FROM excursions WHERE id != %s ORDER BY date_time ASC LIMIT 3',
        (excursion_id,),
    )
    return render_template(
        'excursion_detail.html',
        excursion=exc,
        similar_excursions=similar_excursions,
    )


@app.route('/booking', methods=['GET', 'POST'])
def booking_page():
    selected_id = request.args.get('excursion_id', type=int)
    excursions = db('SELECT * FROM excursions ORDER BY date_time ASC')

    tracking_code = (request.args.get('code') or '').strip().upper()
    tracked_booking = None
    tracked_history = []
    if tracking_code:
        tracked_booking = db(
            'SELECT bookings.id, bookings.booking_code, bookings.seats_count, '
            'bookings.total_price, bookings.status, '
            'excursions.title AS excursion_title, excursions.date_time AS excursion_date '
            'FROM bookings '
            'JOIN excursions ON bookings.excursion_id = excursions.id '
            'WHERE UPPER(bookings.booking_code) = %s',
            (tracking_code,),
            one=True,
        )
        if tracked_booking:
            tracked_history = db(
                'SELECT old_status, new_status, comment, changed_at '
                'FROM booking_status_history '
                'WHERE booking_id = %s ORDER BY changed_at ASC, id ASC',
                (tracked_booking['id'],),
            )
        else:
            flash(f'Заявка с кодом {tracking_code} не найдена', 'error')

    current_client = None
    if current_user.is_authenticated and current_user.role == 'client':
        current_client = db(
            'SELECT * FROM clients WHERE user_id = %s',
            (int(current_user.id),),
            one=True,
        )

    if request.method == 'POST':
        try:
            exc_id = int(request.form.get('excursion_id') or 0)
            seats_count = int(request.form.get('seats_count') or 0)
        except (ValueError, TypeError):
            exc_id = 0
            seats_count = 0
        last_name = (request.form.get('last_name') or '').strip()
        name = (request.form.get('name') or '').strip()
        patronymic = (request.form.get('patronymic') or '').strip() or None
        phone = (request.form.get('phone') or '').strip()
        email = (request.form.get('email') or '').strip()

        exc = db('SELECT * FROM excursions WHERE id = %s', (exc_id,), one=True)
        if not exc or not last_name or not name or not phone or not email or seats_count <= 0:
            flash('Заполните все обязательные поля корректно', 'error')
            return redirect(url_for('booking_page', excursion_id=exc_id))

        if get_free_seats(exc_id) < seats_count:
            flash('Недостаточно свободных мест на выбранную экскурсию', 'error')
            return redirect(url_for('booking_page', excursion_id=exc_id))

        client_user_id = (
            int(current_user.id)
            if current_user.is_authenticated and current_user.role == 'client'
            else None
        )

        client = None
        if client_user_id:
            client = db('SELECT * FROM clients WHERE user_id = %s', (client_user_id,), one=True)
        if not client:
            client = db('SELECT * FROM clients WHERE email = %s', (email,), one=True)

        if client:
            client_id = client['id']
            db(
                'UPDATE clients SET name = %s, last_name = %s, patronymic = %s, '
                'phone = %s, email = %s, user_id = COALESCE(user_id, %s) WHERE id = %s',
                (name, last_name, patronymic, phone, email, client_user_id, client_id),
            )
        else:
            db(
                'INSERT INTO clients (name, last_name, patronymic, phone, email, user_id) '
                'VALUES (%s, %s, %s, %s, %s, %s)',
                (name, last_name, patronymic, phone, email, client_user_id),
            )
            new_client = db('SELECT id FROM clients WHERE email = %s', (email,), one=True)
            client_id = new_client['id']

        booking_code = generate_unique_booking_code()
        total_price = float(exc['price']) * seats_count
        staff_user_id = (
            int(current_user.id)
            if current_user.is_authenticated and current_user.role in ('admin', 'manager')
            else None
        )
        actor_id = int(current_user.id) if current_user.is_authenticated else None

        db(
            'INSERT INTO bookings '
            '(user_id, client_id, excursion_id, booking_code, seats_count, total_price, status) '
            "VALUES (%s, %s, %s, %s, %s, %s, 'pending')",
            (staff_user_id, client_id, exc_id, booking_code, seats_count, total_price),
        )
        created_booking = db(
            'SELECT id FROM bookings WHERE booking_code = %s',
            (booking_code,),
            one=True,
        )
        record_status_history(
            created_booking['id'],
            None,
            'pending',
            actor_id,
            'Заявка оформлена через веб-интерфейс',
        )
        log_audit(
            'BOOKING_CREATE',
            'booking',
            created_booking['id'],
            f'Создана заявка {booking_code} на экскурсию #{exc_id} ({seats_count} мест)',
        )

        flash(f'Заявка оформлена! Код бронирования: {booking_code}', 'success')
        if current_user.is_authenticated and current_user.role == 'client':
            return redirect(url_for('client_dashboard'))
        return redirect(url_for('booking_page', code=booking_code))

    return render_template(
        'booking_form.html',
        excursions=excursions,
        selected_id=selected_id,
        client=current_client,
        tracking_code=tracking_code,
        tracked_booking=tracked_booking,
        tracked_history=tracked_history,
        status_labels=STATUS_LABELS,
    )


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        if current_user.role in ('admin', 'manager'):
            return redirect(url_for('admin_bookings'))
        return redirect(url_for('client_dashboard'))

    form = LoginForm()
    if form.validate_on_submit():
        login_val = form.login.data.strip()
        user_row = db(
            'SELECT u.id, u.login, u.password_hash, u.role_id, u.created_at, '
            'r.code AS role_code, r.name AS role_name '
            'FROM users u '
            'JOIN roles r ON u.role_id = r.id '
            'WHERE u.login = %s',
            (login_val,),
            one=True,
        )
        if not user_row or not check_password_hash(user_row['password_hash'], form.password.data):
            log_audit(
                'LOGIN_FAILED',
                'auth',
                user_row['id'] if user_row else None,
                f'Неудачная попытка входа для логина {login_val}',
                user_id=user_row['id'] if user_row else None,
                user_login=login_val,
            )
            flash('Неверный логин или пароль', 'error')
            return redirect(url_for('login'))

        user = User(user_row)
        login_user(user)
        log_audit(
            'LOGIN_SUCCESS',
            'auth',
            int(user.id),
            f'Успешный вход пользователя {user.login} (роль: {user.role})',
            user_id=int(user.id),
            user_login=user.login,
        )
        flash('Вы успешно вошли в систему', 'success')
        if user.role in ('admin', 'manager'):
            return redirect(url_for('admin_bookings'))
        return redirect(url_for('client_dashboard'))

    return render_template('login.html', form=form)


@app.route('/register', methods=['GET', 'POST'])
def register():
    form = RegisterClientForm()
    if form.validate_on_submit():
        login_val = form.login.data.strip()
        email_val = form.email.data.strip()
        last_name_val = form.last_name.data.strip()
        name_val = form.name.data.strip()
        patronymic_val = (form.patronymic.data or '').strip() or None
        phone_val = form.phone.data.strip()

        existing_login = db('SELECT id FROM users WHERE login = %s', (login_val,), one=True)
        if existing_login:
            flash('Пользователь с таким логином уже существует', 'error')
            return redirect(url_for('register'))

        existing_client = db('SELECT * FROM clients WHERE email = %s', (email_val,), one=True)
        if existing_client and existing_client.get('user_id'):
            flash('Клиент с таким email уже зарегистрирован', 'error')
            return redirect(url_for('register'))

        client_role = get_role_by_code('client')
        password_hash = generate_password_hash(form.password.data)
        db(
            'INSERT INTO users (login, password_hash, role_id) VALUES (%s, %s, %s)',
            (login_val, password_hash, client_role['id']),
        )
        new_user = db('SELECT id FROM users WHERE login = %s', (login_val,), one=True)
        new_user_id = new_user['id']

        if existing_client:
            db(
                'UPDATE clients SET name = %s, last_name = %s, patronymic = %s, '
                'phone = %s, user_id = %s WHERE id = %s',
                (name_val, last_name_val, patronymic_val, phone_val, new_user_id, existing_client['id']),
            )
        else:
            db(
                'INSERT INTO clients (name, last_name, patronymic, phone, email, user_id) '
                'VALUES (%s, %s, %s, %s, %s, %s)',
                (name_val, last_name_val, patronymic_val, phone_val, email_val, new_user_id),
            )

        log_audit(
            'USER_REGISTER',
            'user',
            new_user_id,
            f'Зарегистрирован новый клиент {login_val}',
            user_id=new_user_id,
            user_login=login_val,
        )
        flash('Регистрация прошла успешно! Теперь войдите в систему', 'success')
        return redirect(url_for('login'))

    return render_template('register.html', form=form)


@app.route('/logout')
@login_required
def logout():
    log_audit('LOGOUT', 'auth', int(current_user.id), f'Выход пользователя {current_user.login}')
    logout_user()
    flash('Вы вышли из системы', 'info')
    return redirect(url_for('index'))


# ==================== ИСТОРИЯ СТАТУСОВ ЗАЯВКИ (МОДУЛЬ № 4) ====================


@app.route('/bookings/<int:booking_id>/history')
@login_required
def booking_history(booking_id):
    booking = db(
        'SELECT b.*, c.last_name, c.name, c.patronymic, c.user_id AS client_user_id, '
        'e.title AS excursion_title, e.date_time AS excursion_date '
        'FROM bookings b '
        'JOIN clients c ON b.client_id = c.id '
        'JOIN excursions e ON b.excursion_id = e.id '
        'WHERE b.id = %s',
        (booking_id,),
        one=True,
    )
    if not booking:
        abort(404)

    if current_user.role == 'client':
        if booking['client_user_id'] != int(current_user.id):
            log_audit(
                'ACCESS_DENIED',
                'booking',
                booking_id,
                f'Попытка клиента {current_user.login} просмотреть чужую историю заявки #{booking_id}',
            )
            abort(403)

    history = db(
        'SELECT h.*, u.login AS changed_by_login, r.name AS changed_by_role '
        'FROM booking_status_history h '
        'LEFT JOIN users u ON h.changed_by = u.id '
        'LEFT JOIN roles r ON u.role_id = r.id '
        'WHERE h.booking_id = %s '
        'ORDER BY h.changed_at ASC, h.id ASC',
        (booking_id,),
    )
    return render_template(
        'booking_history.html',
        booking=booking,
        history=history,
        status_labels=STATUS_LABELS,
    )


# ==================== ЛИЧНЫЙ КАБИНЕТ КЛИЕНТА ====================


@app.route('/client/dashboard')
@roles_required('client')
def client_dashboard():
    status_filter = request.args.get('status', '')
    client = db('SELECT * FROM clients WHERE user_id = %s', (int(current_user.id),), one=True)
    bookings = []

    if client:
        sql = (
            'SELECT bookings.*, excursions.title AS excursion_title, '
            'excursions.date_time AS excursion_date '
            'FROM bookings '
            'JOIN excursions ON bookings.excursion_id = excursions.id '
            'WHERE bookings.client_id = %s'
        )
        params = [client['id']]

        if status_filter in STATUS_LABELS:
            sql += ' AND bookings.status = %s'
            params.append(status_filter)

        sql += ' ORDER BY bookings.id DESC'
        bookings = db(sql, tuple(params))
    else:
        client = {
            'name': current_user.login,
            'last_name': '',
            'patronymic': None,
            'phone': '',
            'email': '',
        }

    return render_template(
        'client_dashboard.html',
        client=client,
        bookings=bookings,
        status_filter=status_filter,
        status_labels=STATUS_LABELS,
    )


@app.route('/client/profile', methods=['GET', 'POST'])
@roles_required('client')
def client_profile():
    client = db('SELECT * FROM clients WHERE user_id = %s', (int(current_user.id),), one=True)
    form = ClientProfileForm()

    if request.method == 'GET' and client:
        form.last_name.data = client['last_name']
        form.name.data = client['name']
        form.patronymic.data = client['patronymic']
        form.phone.data = client['phone']
        form.email.data = client['email']

    if form.validate_on_submit():
        last_name_val = form.last_name.data.strip()
        name_val = form.name.data.strip()
        patronymic_val = (form.patronymic.data or '').strip() or None
        phone_val = form.phone.data.strip()
        email_val = form.email.data.strip()

        if client:
            duplicate = db(
                'SELECT id FROM clients WHERE email = %s AND id != %s',
                (email_val, client['id']),
                one=True,
            )
            if duplicate:
                flash('Этот email уже используется другим клиентом', 'error')
                return redirect(url_for('client_profile'))

            db(
                'UPDATE clients SET last_name = %s, name = %s, patronymic = %s, '
                'phone = %s, email = %s WHERE id = %s',
                (last_name_val, name_val, patronymic_val, phone_val, email_val, client['id']),
            )
            client_id = client['id']
        else:
            duplicate = db('SELECT id FROM clients WHERE email = %s', (email_val,), one=True)
            if duplicate:
                flash('Этот email уже используется другим клиентом', 'error')
                return redirect(url_for('client_profile'))

            db(
                'INSERT INTO clients (last_name, name, patronymic, phone, email, user_id) '
                'VALUES (%s, %s, %s, %s, %s, %s)',
                (last_name_val, name_val, patronymic_val, phone_val, email_val, int(current_user.id)),
            )
            client_id = db('SELECT id FROM clients WHERE user_id = %s', (int(current_user.id),), one=True)['id']

        log_audit('PROFILE_UPDATE', 'client', client_id, f'Клиент {current_user.login} обновил профиль')
        flash('Контактные данные обновлены', 'success')
        return redirect(url_for('client_dashboard'))

    return render_template('client_profile.html', form=form)


@app.route('/client/password', methods=['GET', 'POST'])
@roles_required('admin', 'manager', 'client')
def client_change_password():
    form = ChangePasswordForm()
    if form.validate_on_submit():
        user_row = db('SELECT password_hash FROM users WHERE id = %s', (int(current_user.id),), one=True)
        if not user_row or not check_password_hash(user_row['password_hash'], form.old_password.data):
            flash('Неверный текущий пароль', 'error')
            return redirect(url_for('client_change_password'))

        new_hash = generate_password_hash(form.new_password.data)
        db('UPDATE users SET password_hash = %s WHERE id = %s', (new_hash, int(current_user.id)))
        log_audit('PASSWORD_CHANGE', 'user', int(current_user.id), 'Пользователь сменил пароль')
        flash('Пароль успешно изменён', 'success')
        if current_user.role in ('admin', 'manager'):
            return redirect(url_for('admin_bookings'))
        return redirect(url_for('client_dashboard'))

    return render_template('client_password.html', form=form)


@app.route('/client/bookings/<int:booking_id>/cancel', methods=['POST'])
@roles_required('client')
def client_cancel_booking(booking_id):
    client = db('SELECT id FROM clients WHERE user_id = %s', (int(current_user.id),), one=True)
    if not client:
        flash('Профиль клиента не найден', 'error')
        return redirect(url_for('client_dashboard'))

    booking = db(
        'SELECT * FROM bookings WHERE id = %s AND client_id = %s',
        (booking_id, client['id']),
        one=True,
    )
    if not booking:
        abort(403)

    ok, _, _, msg = change_booking_status_core(
        booking,
        'cancelled',
        int(current_user.id),
        'client',
        actor_login=current_user.login,
        comment='Отменена клиентом в личном кабинете',
    )
    flash('Заявка отменена' if ok else msg, 'info' if ok else 'error')
    return redirect(url_for('client_dashboard'))


# ==================== ПАНЕЛЬ МЕНЕДЖЕРА И АДМИНИСТРАТОРА ====================


@app.route('/admin/bookings')
@roles_required('admin', 'manager')
def admin_bookings():
    search = request.args.get('search', '').strip()
    status = request.args.get('status', '')

    sql = (
        'SELECT bookings.id, bookings.booking_code, bookings.seats_count, '
        'bookings.total_price, bookings.status, '
        'clients.last_name, clients.name, clients.patronymic, '
        'excursions.title AS excursion_title, excursions.date_time AS excursion_date '
        'FROM bookings '
        'JOIN clients ON bookings.client_id = clients.id '
        'JOIN excursions ON bookings.excursion_id = excursions.id '
        'WHERE (bookings.booking_code LIKE %s OR clients.last_name LIKE %s '
        'OR clients.name LIKE %s OR excursions.title LIKE %s)'
    )
    like_val = f'%{search}%'
    params = [like_val, like_val, like_val, like_val]

    if status in STATUS_LABELS:
        sql += ' AND bookings.status = %s'
        params.append(status)

    sql += ' ORDER BY bookings.id DESC'
    bookings = db(sql, tuple(params))

    stats_row = db(
        'SELECT '
        'COUNT(*) AS total_count, '
        "SUM(CASE WHEN status IN ('pending', 'in_review') THEN 1 ELSE 0 END) AS active_count, "
        "COALESCE(SUM(CASE WHEN status IN ('confirmed', 'completed') THEN total_price ELSE 0 END), 0) "
        'AS confirmed_sum '
        'FROM bookings',
        one=True,
    )
    stats = {
        'total_count': int(stats_row['total_count'] or 0),
        'active_count': int(stats_row['active_count'] or 0),
        'confirmed_sum': float(stats_row['confirmed_sum'] or 0),
    }

    return render_template(
        'admin_bookings.html',
        bookings=bookings,
        search=search,
        status=status,
        stats=stats,
        status_labels=STATUS_LABELS,
        allowed_transitions=ALLOWED_TRANSITIONS,
    )


@app.route('/admin/bookings/<int:booking_id>/status', methods=['POST'])
@roles_required('admin', 'manager')
def change_booking_status(booking_id):
    new_status = (request.form.get('status') or '').strip()
    comment = (request.form.get('comment') or '').strip()
    booking = db('SELECT * FROM bookings WHERE id = %s', (booking_id,), one=True)
    if not booking:
        abort(404)

    ok, _, _, msg = change_booking_status_core(
        booking,
        new_status,
        int(current_user.id),
        current_user.role,
        actor_login=current_user.login,
        comment=comment or f'Статус изменён сотрудником ({current_user.role_name})',
    )
    flash(msg, 'success' if ok else 'error')
    return redirect(url_for('admin_bookings'))


@app.route('/admin/bookings/<int:booking_id>/delete', methods=['POST'])
@roles_required('admin')
def admin_booking_delete(booking_id):
    booking = db('SELECT * FROM bookings WHERE id = %s', (booking_id,), one=True)
    if not booking:
        abort(404)
    db('DELETE FROM bookings WHERE id = %s', (booking_id,))
    log_audit(
        'BOOKING_DELETE',
        'booking',
        booking_id,
        f"Удалена заявка {booking['booking_code']}",
    )
    flash(f"Заявка {booking['booking_code']} удалена", 'success')
    return redirect(url_for('admin_bookings'))


@app.route('/admin/excursions')
@roles_required('admin', 'manager')
def admin_excursions():
    search = request.args.get('search', '').strip()
    period = request.args.get('period', 'all')

    sql = 'SELECT * FROM excursions WHERE title LIKE %s'
    params = [f'%{search}%']

    if period == 'upcoming':
        sql += ' AND date_time >= NOW()'
    elif period == 'past':
        sql += ' AND date_time < NOW()'

    sql += ' ORDER BY date_time ASC'
    excursions = db(sql, tuple(params))
    return render_template('admin_excursions.html', excursions=excursions, search=search, period=period)


@app.route('/admin/excursions/new', methods=['GET', 'POST'])
@roles_required('admin', 'manager')
def admin_excursion_new():
    form = ExcursionForm()
    if form.validate_on_submit():
        img_path_db = None
        file = form.image_url.data
        if file and file.filename:
            filename = secure_filename(file.filename)
            os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
            img_path_db = f'/static/uploads/{filename}'

        dt_str = datetime.strptime(form.date_time.data, '%Y-%m-%dT%H:%M').strftime('%Y-%m-%d %H:%M:%S')
        db(
            'INSERT INTO excursions '
            '(title, description, duration_hours, date_time, price, capacity, image_url) '
            'VALUES (%s, %s, %s, %s, %s, %s, %s)',
            (
                form.title.data,
                form.description.data,
                form.duration_hours.data,
                dt_str,
                form.price.data,
                form.capacity.data,
                img_path_db,
            ),
        )
        created = db('SELECT id FROM excursions ORDER BY id DESC LIMIT 1', one=True)
        log_audit(
            'EXCURSION_CREATE',
            'excursion',
            created['id'] if created else None,
            f'Добавлена экскурсия «{form.title.data}»',
        )
        flash('Экскурсия добавлена', 'success')
        return redirect(url_for('admin_excursions'))

    return render_template('excursion_form.html', form=form, excursion=None)


@app.route('/admin/excursions/<int:excursion_id>/edit', methods=['GET', 'POST'])
@roles_required('admin', 'manager')
def admin_excursion_edit(excursion_id):
    excursion = db('SELECT * FROM excursions WHERE id = %s', (excursion_id,), one=True)
    if not excursion:
        abort(404)

    form = ExcursionForm()
    if request.method == 'GET':
        form.title.data = excursion['title']
        form.description.data = excursion['description']
        form.duration_hours.data = excursion['duration_hours']
        form.price.data = excursion['price']
        form.capacity.data = excursion['capacity']
        if isinstance(excursion.get('date_time'), datetime):
            form.date_time.data = excursion['date_time'].strftime('%Y-%m-%dT%H:%M')

    if form.validate_on_submit():
        file = form.image_url.data
        if file and file.filename:
            filename = secure_filename(file.filename)
            os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
            img_path_db = f'/static/uploads/{filename}'
        else:
            img_path_db = excursion.get('image_url')

        dt_str = datetime.strptime(form.date_time.data, '%Y-%m-%dT%H:%M').strftime('%Y-%m-%d %H:%M:%S')
        db(
            'UPDATE excursions SET title=%s, description=%s, duration_hours=%s, '
            'date_time=%s, price=%s, capacity=%s, image_url=%s WHERE id=%s',
            (
                form.title.data,
                form.description.data,
                form.duration_hours.data,
                dt_str,
                form.price.data,
                form.capacity.data,
                img_path_db,
                excursion_id,
            ),
        )
        log_audit(
            'EXCURSION_UPDATE',
            'excursion',
            excursion_id,
            f'Обновлена экскурсия «{form.title.data}»',
        )
        flash('Экскурсия обновлена', 'success')
        return redirect(url_for('admin_excursions'))

    return render_template('excursion_form.html', form=form, excursion=excursion)


@app.route('/admin/excursions/<int:excursion_id>/delete', methods=['POST'])
@roles_required('admin')
def admin_excursion_delete(excursion_id):
    exc = db('SELECT id, title FROM excursions WHERE id = %s', (excursion_id,), one=True)
    if not exc:
        abort(404)

    has_bookings = db('SELECT id FROM bookings WHERE excursion_id = %s LIMIT 1', (excursion_id,), one=True)
    if has_bookings:
        flash('Нельзя удалить экскурсию, по которой есть заявки', 'error')
        return redirect(url_for('admin_excursions'))

    db('DELETE FROM excursions WHERE id = %s', (excursion_id,))
    log_audit('EXCURSION_DELETE', 'excursion', excursion_id, f"Удалена экскурсия «{exc['title']}»")
    flash('Экскурсия удалена', 'success')
    return redirect(url_for('admin_excursions'))


@app.route('/admin/clients')
@roles_required('admin', 'manager')
def admin_clients():
    search = request.args.get('search', '').strip()
    if search:
        like_val = f'%{search}%'
        clients = db(
            'SELECT * FROM clients '
            'WHERE last_name LIKE %s OR name LIKE %s OR phone LIKE %s OR email LIKE %s '
            'ORDER BY id ASC',
            (like_val, like_val, like_val, like_val),
        )
    else:
        clients = db('SELECT * FROM clients ORDER BY id ASC')

    return render_template('admin_clients.html', clients=clients, search=search)


# ==================== РАЗДЕЛЫ ТОЛЬКО ДЛЯ АДМИНИСТРАТОРА ====================


@app.route('/admin/staff')
@roles_required('admin')
def admin_staff():
    staff = db(
        'SELECT u.id, u.login, u.created_at, r.code AS role_code, r.name AS role_name '
        'FROM users u '
        'JOIN roles r ON u.role_id = r.id '
        'ORDER BY u.id ASC'
    )
    return render_template('admin_staff.html', staff=staff)


@app.route('/admin/staff/new', methods=['GET', 'POST'])
@roles_required('admin')
def admin_staff_new():
    roles = db('SELECT id, name, code FROM roles ORDER BY id ASC')
    form = StaffForm()
    form.role_id.choices = [(r['id'], f"{r['name']} ({r['code']})") for r in roles]

    if form.validate_on_submit():
        if not form.password.data:
            flash('Укажите пароль для нового пользователя', 'error')
            return redirect(url_for('admin_staff_new'))

        login_val = form.login.data.strip()
        exists = db('SELECT id FROM users WHERE login = %s', (login_val,), one=True)
        if exists:
            flash('Такой логин уже существует', 'error')
            return redirect(url_for('admin_staff_new'))

        db(
            'INSERT INTO users (login, password_hash, role_id) VALUES (%s, %s, %s)',
            (login_val, generate_password_hash(form.password.data), form.role_id.data),
        )
        created = db('SELECT id FROM users WHERE login = %s', (login_val,), one=True)
        log_audit(
            'USER_CREATE',
            'user',
            created['id'] if created else None,
            f'Создан пользователь {login_val} (role_id={form.role_id.data})',
        )
        flash('Пользователь добавлен', 'success')
        return redirect(url_for('admin_staff'))

    return render_template('staff_form.html', form=form, user=None)


@app.route('/admin/staff/<int:user_id>/edit', methods=['GET', 'POST'])
@roles_required('admin')
def admin_staff_edit(user_id):
    user_row = db('SELECT * FROM users WHERE id = %s', (user_id,), one=True)
    if not user_row:
        abort(404)

    roles = db('SELECT id, name, code FROM roles ORDER BY id ASC')
    form = StaffForm()
    form.role_id.choices = [(r['id'], f"{r['name']} ({r['code']})") for r in roles]

    if request.method == 'GET':
        form.login.data = user_row['login']
        form.role_id.data = user_row['role_id']

    if form.validate_on_submit():
        login_val = form.login.data.strip()
        duplicate = db(
            'SELECT id FROM users WHERE login = %s AND id != %s',
            (login_val, user_id),
            one=True,
        )
        if duplicate:
            flash('Такой логин уже занят', 'error')
            return redirect(url_for('admin_staff_edit', user_id=user_id))

        if int(current_user.id) == user_id and form.role_id.data != user_row['role_id']:
            flash('Нельзя изменить собственную роль администратора', 'error')
            return redirect(url_for('admin_staff_edit', user_id=user_id))

        if form.password.data:
            db(
                'UPDATE users SET login = %s, role_id = %s, password_hash = %s WHERE id = %s',
                (login_val, form.role_id.data, generate_password_hash(form.password.data), user_id),
            )
        else:
            db(
                'UPDATE users SET login = %s, role_id = %s WHERE id = %s',
                (login_val, form.role_id.data, user_id),
            )

        action_name = 'ROLE_CHANGE' if form.role_id.data != user_row['role_id'] else 'USER_UPDATE'
        log_audit(
            action_name,
            'user',
            user_id,
            f'Обновлён пользователь {login_val} (role_id: {user_row["role_id"]} -> {form.role_id.data})',
        )
        flash('Данные пользователя сохранены', 'success')
        return redirect(url_for('admin_staff'))

    return render_template('staff_form.html', form=form, user=user_row)


@app.route('/admin/staff/<int:user_id>/delete', methods=['POST'])
@roles_required('admin')
def admin_staff_delete(user_id):
    if int(current_user.id) == user_id:
        flash('Нельзя удалить собственную учётную запись', 'error')
        return redirect(url_for('admin_staff'))

    user_row = db('SELECT id, login FROM users WHERE id = %s', (user_id,), one=True)
    if not user_row:
        abort(404)

    db('DELETE FROM users WHERE id = %s', (user_id,))
    log_audit('USER_DELETE', 'user', user_id, f"Удалён пользователь {user_row['login']}")
    flash('Пользователь удалён', 'success')
    return redirect(url_for('admin_staff'))


@app.route('/admin/audit')
@roles_required('admin')
def admin_audit():
    search = request.args.get('search', '').strip()
    action_filter = request.args.get('action', '').strip()

    sql = (
        "SELECT * FROM audit_logs "
        "WHERE (COALESCE(user_login, '') LIKE %s "
        "OR COALESCE(details, '') LIKE %s "
        "OR COALESCE(ip_address, '') LIKE %s)"
    )
    like_val = f'%{search}%'
    params = [like_val, like_val, like_val]

    if action_filter:
        sql += ' AND action = %s'
        params.append(action_filter)

    sql += ' ORDER BY created_at DESC, id DESC LIMIT 200'
    logs = db(sql, tuple(params))

    action_rows = db('SELECT DISTINCT action FROM audit_logs ORDER BY action ASC')
    actions = [r['action'] for r in action_rows]
    return render_template(
        'admin_audit.html',
        logs=logs,
        search=search,
        action_filter=action_filter,
        actions=actions,
    )


# ==================== REST API (JSON) — 15 ОПЕРАЦИЙ С RBAC ====================


# 1. Публично: список экскурсий
@app.route('/api/excursions', methods=['GET'])
def api_excursions():
    search = request.args.get('search', '').strip()
    if search:
        rows = db('SELECT * FROM excursions WHERE title LIKE %s ORDER BY id ASC', (f'%{search}%',))
    else:
        rows = db('SELECT * FROM excursions ORDER BY id ASC')

    for r in rows:
        r['free_seats'] = get_free_seats(r['id'])
        if isinstance(r.get('date_time'), datetime):
            r['date_time'] = r['date_time'].isoformat()
        if r.get('duration_hours') is not None:
            r['duration_hours'] = float(r['duration_hours'])
        if r.get('price') is not None:
            r['price'] = float(r['price'])
    return jsonify(rows), 200


# 2. Публично: карточка экскурсии
@app.route('/api/excursions/<int:excursion_id>', methods=['GET'])
def api_excursion_detail(excursion_id):
    row = db('SELECT * FROM excursions WHERE id = %s', (excursion_id,), one=True)
    if not row:
        return jsonify({'error': 'NOT_FOUND', 'message': 'Экскурсия не найдена'}), 404
    row['free_seats'] = get_free_seats(excursion_id)
    if isinstance(row.get('date_time'), datetime):
        row['date_time'] = row['date_time'].isoformat()
    if row.get('duration_hours') is not None:
        row['duration_hours'] = float(row['duration_hours'])
    if row.get('price') is not None:
        row['price'] = float(row['price'])
    return jsonify(row), 200


# 3. Администратор / Менеджер: добавление экскурсии
@app.route('/api/excursions', methods=['POST'])
@csrf.exempt
@api_roles_required('admin', 'manager')
def api_add_excursion():
    data = request.get_json(silent=True)
    if not data:
        return jsonify({'error': 'BAD_REQUEST', 'message': 'Нет JSON-данных'}), 400

    title = (data.get('title') or '').strip()
    description = (data.get('description') or '').strip()
    duration_hours = data.get('duration_hours')
    date_time = (data.get('date_time') or '').strip()
    price = data.get('price')
    capacity = data.get('capacity')
    image_url = data.get('image_url')

    if not title or not description or duration_hours is None or not date_time or price is None or capacity is None:
        return jsonify({'error': 'BAD_REQUEST', 'message': 'Заполните все обязательные поля экскурсии'}), 400

    try:
        duration_val = float(duration_hours)
        price_val = float(price)
        capacity_val = int(capacity)
        dt_val = datetime.fromisoformat(date_time).strftime('%Y-%m-%d %H:%M:%S')
    except (ValueError, TypeError):
        return jsonify({'error': 'BAD_REQUEST', 'message': 'Некорректный формат числовых полей или даты'}), 400

    if duration_val <= 0 or price_val < 0 or capacity_val <= 0:
        return jsonify({'error': 'BAD_REQUEST', 'message': 'Недопустимые значения параметров экскурсии'}), 400

    db(
        'INSERT INTO excursions (title, description, duration_hours, date_time, price, capacity, image_url) '
        'VALUES (%s, %s, %s, %s, %s, %s, %s)',
        (title, description, duration_val, dt_val, price_val, capacity_val, image_url),
    )
    created = db('SELECT * FROM excursions ORDER BY id DESC LIMIT 1', one=True)
    log_audit(
        'EXCURSION_CREATE',
        'excursion',
        created['id'],
        f'Создана экскурсия «{title}» через REST API',
        user_id=g.api_actor['user_id'],
        user_login=g.api_actor['login'],
    )
    created['duration_hours'] = float(created['duration_hours'])
    created['price'] = float(created['price'])
    if isinstance(created.get('date_time'), datetime):
        created['date_time'] = created['date_time'].isoformat()
    return jsonify(created), 201


# 4. Администратор / Менеджер: редактирование экскурсии
@app.route('/api/excursions/<int:excursion_id>', methods=['PUT'])
@csrf.exempt
@api_roles_required('admin', 'manager')
def api_update_excursion(excursion_id):
    exc = db('SELECT * FROM excursions WHERE id = %s', (excursion_id,), one=True)
    if not exc:
        return jsonify({'error': 'NOT_FOUND', 'message': 'Экскурсия не найдена'}), 404

    data = request.get_json(silent=True)
    if not data:
        return jsonify({'error': 'BAD_REQUEST', 'message': 'Нет JSON-данных'}), 400

    title = (data.get('title') if 'title' in data else exc['title'] or '').strip()
    description = (data.get('description') if 'description' in data else exc['description'] or '').strip()
    if not title or not description:
        return jsonify({'error': 'BAD_REQUEST', 'message': 'Название и описание не могут быть пустыми'}), 400

    try:
        duration_val = float(data.get('duration_hours', exc['duration_hours']))
        price_val = float(data.get('price', exc['price']))
        capacity_val = int(data.get('capacity', exc['capacity']))
        if 'date_time' in data and data['date_time']:
            dt_val = datetime.fromisoformat(str(data['date_time'])).strftime('%Y-%m-%d %H:%M:%S')
        else:
            dt_val = (
                exc['date_time'].strftime('%Y-%m-%d %H:%M:%S')
                if isinstance(exc['date_time'], datetime)
                else str(exc['date_time'])
            )
    except (ValueError, TypeError):
        return jsonify({'error': 'BAD_REQUEST', 'message': 'Некорректные данные для обновления'}), 400

    image_url = data.get('image_url', exc['image_url'])
    db(
        'UPDATE excursions SET title=%s, description=%s, duration_hours=%s, date_time=%s, '
        'price=%s, capacity=%s, image_url=%s WHERE id=%s',
        (title, description, duration_val, dt_val, price_val, capacity_val, image_url, excursion_id),
    )
    log_audit(
        'EXCURSION_UPDATE',
        'excursion',
        excursion_id,
        f'Обновлена экскурсия #{excursion_id} через REST API',
        user_id=g.api_actor['user_id'],
        user_login=g.api_actor['login'],
    )
    return jsonify({'message': 'Экскурсия обновлена', 'id': excursion_id}), 200


# 5. Только Администратор: удаление экскурсии
@app.route('/api/excursions/<int:excursion_id>', methods=['DELETE'])
@csrf.exempt
@api_roles_required('admin')
def api_delete_excursion(excursion_id):
    exc = db('SELECT id, title FROM excursions WHERE id = %s', (excursion_id,), one=True)
    if not exc:
        return jsonify({'error': 'NOT_FOUND', 'message': 'Экскурсия не найдена'}), 404

    has_bookings = db('SELECT id FROM bookings WHERE excursion_id = %s LIMIT 1', (excursion_id,), one=True)
    if has_bookings:
        return jsonify({
            'error': 'CONFLICT',
            'message': 'Нельзя удалить экскурсию, по которой есть заявки',
        }), 409

    db('DELETE FROM excursions WHERE id = %s', (excursion_id,))
    log_audit(
        'EXCURSION_DELETE',
        'excursion',
        excursion_id,
        f"Удалена экскурсия «{exc['title']}» через REST API",
        user_id=g.api_actor['user_id'],
        user_login=g.api_actor['login'],
    )
    return jsonify({'message': 'Экскурсия удалена'}), 200


# 6. Администратор / Менеджер: список всех заявок
@app.route('/api/bookings', methods=['GET'])
@api_roles_required('admin', 'manager')
def api_bookings():
    status = request.args.get('status', '').strip()
    if status:
        rows = db('SELECT * FROM bookings WHERE status = %s ORDER BY id DESC', (status,))
    else:
        rows = db('SELECT * FROM bookings ORDER BY id DESC')

    for r in rows:
        if isinstance(r.get('created_at'), datetime):
            r['created_at'] = r['created_at'].isoformat()
        if r.get('total_price') is not None:
            r['total_price'] = float(r['total_price'])
    return jsonify(rows), 200


# 7. Публично: просмотр заявки по ID
@app.route('/api/bookings/<int:booking_id>', methods=['GET'])
def api_booking_detail(booking_id):
    row = db('SELECT * FROM bookings WHERE id = %s', (booking_id,), one=True)
    if not row:
        return jsonify({'error': 'NOT_FOUND', 'message': 'Заявка не найдена'}), 404
    if isinstance(row.get('created_at'), datetime):
        row['created_at'] = row['created_at'].isoformat()
    if row.get('total_price') is not None:
        row['total_price'] = float(row['total_price'])
    return jsonify(row), 200


# 8. Публично: оформление новой заявки
@app.route('/api/bookings', methods=['POST'])
@csrf.exempt
def api_add_booking():
    data = request.get_json(silent=True)
    if not data:
        return jsonify({'error': 'BAD_REQUEST', 'message': 'Нет JSON-данных'}), 400

    exc_id = data.get('excursion_id')
    phone = (data.get('phone') or '').strip()
    email = (data.get('email') or '').strip()

    last_name = (data.get('last_name') or '').strip()
    name = (data.get('name') or '').strip()
    patronymic = (data.get('patronymic') or '').strip() or None
    if (not last_name or not name) and data.get('full_name'):
        parts = str(data['full_name']).strip().split()
        last_name = parts[0] if len(parts) >= 1 else ''
        name = parts[1] if len(parts) >= 2 else last_name
        patronymic = parts[2] if len(parts) >= 3 else None

    try:
        seats_count = int(data.get('seats_count') or 0)
    except (ValueError, TypeError):
        seats_count = 0

    if not exc_id or not last_name or not name or not phone or not email or seats_count <= 0:
        return jsonify({'error': 'BAD_REQUEST', 'message': 'Передайте корректные данные заявки'}), 400

    exc = db('SELECT * FROM excursions WHERE id = %s', (exc_id,), one=True)
    if not exc:
        return jsonify({'error': 'NOT_FOUND', 'message': 'Экскурсия не найдена'}), 404

    if get_free_seats(exc_id) < seats_count:
        return jsonify({'error': 'INSUFFICIENT_SEATS', 'message': 'Недостаточно свободных мест'}), 409

    client = db('SELECT * FROM clients WHERE email = %s', (email,), one=True)
    if client:
        client_id = client['id']
        db(
            'UPDATE clients SET name = %s, last_name = %s, patronymic = %s, phone = %s WHERE id = %s',
            (name, last_name, patronymic, phone, client_id),
        )
    else:
        db(
            'INSERT INTO clients (name, last_name, patronymic, phone, email) VALUES (%s, %s, %s, %s, %s)',
            (name, last_name, patronymic, phone, email),
        )
        client_id = db('SELECT id FROM clients WHERE email = %s', (email,), one=True)['id']

    code = generate_unique_booking_code()
    total_price = float(exc['price']) * seats_count
    db(
        'INSERT INTO bookings '
        '(user_id, client_id, excursion_id, booking_code, seats_count, total_price, status) '
        "VALUES (%s, %s, %s, %s, %s, %s, 'pending')",
        (None, client_id, exc_id, code, seats_count, total_price),
    )
    created = db('SELECT id FROM bookings WHERE booking_code = %s', (code,), one=True)
    record_status_history(created['id'], None, 'pending', None, 'Заявка оформлена через REST API')
    log_audit(
        'BOOKING_CREATE',
        'booking',
        created['id'],
        f'Создана заявка {code} через REST API ({seats_count} мест)',
    )
    return jsonify({
        'id': created['id'],
        'booking_code': code,
        'total_price': total_price,
        'status': 'pending',
    }), 201


# 9. Администратор / Менеджер: изменение количества мест в заявке
@app.route('/api/bookings/<int:booking_id>', methods=['PUT'])
@csrf.exempt
@api_roles_required('admin', 'manager')
def api_update_booking(booking_id):
    booking = db('SELECT * FROM bookings WHERE id = %s', (booking_id,), one=True)
    if not booking:
        return jsonify({'error': 'NOT_FOUND', 'message': 'Заявка не найдена'}), 404

    data = request.get_json(silent=True)
    if not data:
        return jsonify({'error': 'BAD_REQUEST', 'message': 'Нет JSON-данных'}), 400

    try:
        seats_count = int(data.get('seats_count', booking['seats_count']))
    except (ValueError, TypeError):
        return jsonify({'error': 'BAD_REQUEST', 'message': 'Некорректное количество мест'}), 400

    if seats_count <= 0:
        return jsonify({'error': 'BAD_REQUEST', 'message': 'Количество мест должно быть больше 0'}), 400

    exc = db('SELECT price FROM excursions WHERE id = %s', (booking['excursion_id'],), one=True)
    free = get_free_seats(booking['excursion_id'])
    if booking['status'] in ('confirmed', 'completed'):
        free += int(booking['seats_count'])
    if free < seats_count:
        return jsonify({'error': 'INSUFFICIENT_SEATS', 'message': 'Недостаточно свободных мест'}), 409

    total_price = float(exc['price']) * seats_count
    db(
        'UPDATE bookings SET seats_count = %s, total_price = %s WHERE id = %s',
        (seats_count, total_price, booking_id),
    )
    log_audit(
        'BOOKING_UPDATE',
        'booking',
        booking_id,
        f"Изменено число мест в заявке {booking['booking_code']} на {seats_count}",
        user_id=g.api_actor['user_id'],
        user_login=g.api_actor['login'],
    )
    return jsonify({'id': booking_id, 'seats_count': seats_count, 'total_price': total_price}), 200


# 10. Только Администратор: удаление заявки
@app.route('/api/bookings/<int:booking_id>', methods=['DELETE'])
@csrf.exempt
@api_roles_required('admin')
def api_delete_booking(booking_id):
    booking = db('SELECT id, booking_code FROM bookings WHERE id = %s', (booking_id,), one=True)
    if not booking:
        return jsonify({'error': 'NOT_FOUND', 'message': 'Заявка не найдена'}), 404

    db('DELETE FROM bookings WHERE id = %s', (booking_id,))
    log_audit(
        'BOOKING_DELETE',
        'booking',
        booking_id,
        f"Удалена заявка {booking['booking_code']} через REST API",
        user_id=g.api_actor['user_id'],
        user_login=g.api_actor['login'],
    )
    return jsonify({'message': 'Заявка удалена'}), 200


# 11. Администратор / Менеджер: смена статуса заявки по матрице переходов (Модуль № 4)
@app.route('/api/bookings/<int:booking_id>/status', methods=['PATCH'])
@csrf.exempt
@api_roles_required('admin', 'manager')
def api_update_booking_status(booking_id):
    booking = db('SELECT * FROM bookings WHERE id = %s', (booking_id,), one=True)
    if not booking:
        return jsonify({'error': 'NOT_FOUND', 'message': 'Заявка не найдена'}), 404

    data = request.get_json(silent=True)
    if not data or 'status' not in data:
        return jsonify({'error': 'BAD_REQUEST', 'message': 'Укажите поле status'}), 400

    new_status = str(data['status']).strip()
    comment = data.get('comment') or f"Изменение статуса через REST API ({g.api_actor['role']})"

    ok, code, err_code, msg = change_booking_status_core(
        booking,
        new_status,
        g.api_actor['user_id'],
        g.api_actor['role'],
        actor_login=g.api_actor['login'],
        comment=comment,
    )
    if not ok:
        return jsonify({'error': err_code, 'message': msg}), code

    return jsonify({
        'id': booking_id,
        'booking_code': booking['booking_code'],
        'old_status': booking['status'],
        'status': new_status,
    }), 200


# 12. [НОВЫЙ v2.0] История переходов статусов заявки (admin, manager, client — свои)
@app.route('/api/bookings/<int:booking_id>/history', methods=['GET'])
@api_roles_required('admin', 'manager', 'client')
def api_booking_history(booking_id):
    booking = db(
        'SELECT b.id, b.booking_code, b.status, c.user_id AS client_user_id '
        'FROM bookings b '
        'JOIN clients c ON b.client_id = c.id '
        'WHERE b.id = %s',
        (booking_id,),
        one=True,
    )
    if not booking:
        return jsonify({'error': 'NOT_FOUND', 'message': 'Заявка не найдена'}), 404

    if g.api_actor['role'] == 'client' and booking['client_user_id'] != g.api_actor['user_id']:
        log_audit(
            'API_ACCESS_DENIED',
            'booking',
            booking_id,
            f"Клиент {g.api_actor['login']} попытался получить чужую историю #{booking_id}",
            user_id=g.api_actor['user_id'],
            user_login=g.api_actor['login'],
        )
        return jsonify({'error': 'FORBIDDEN', 'message': 'Доступ разрешён только к своим заявкам'}), 403

    rows = db(
        'SELECT h.id, h.booking_id, h.old_status, h.new_status, h.changed_by, '
        'u.login AS changed_by_login, h.comment, h.changed_at '
        'FROM booking_status_history h '
        'LEFT JOIN users u ON h.changed_by = u.id '
        'WHERE h.booking_id = %s '
        'ORDER BY h.changed_at ASC, h.id ASC',
        (booking_id,),
    )
    for r in rows:
        if isinstance(r.get('changed_at'), datetime):
            r['changed_at'] = r['changed_at'].isoformat()
    return jsonify({
        'booking_id': booking['id'],
        'booking_code': booking['booking_code'],
        'current_status': booking['status'],
        'history': rows,
    }), 200


# 13. [НОВЫЙ v2.0] Просмотр журнала аудита (только admin)
@app.route('/api/audit-logs', methods=['GET'])
@api_roles_required('admin')
def api_audit_logs():
    action_filter = request.args.get('action', '').strip()
    limit = min(max(request.args.get('limit', 50, type=int), 1), 200)

    if action_filter:
        rows = db(
            'SELECT * FROM audit_logs WHERE action = %s ORDER BY created_at DESC, id DESC LIMIT %s',
            (action_filter, limit),
        )
    else:
        rows = db('SELECT * FROM audit_logs ORDER BY created_at DESC, id DESC LIMIT %s', (limit,))

    for r in rows:
        if isinstance(r.get('created_at'), datetime):
            r['created_at'] = r['created_at'].isoformat()
    return jsonify(rows), 200


# 14. [НОВЫЙ v2.0] Получение справочника ролей (только admin)
@app.route('/api/roles', methods=['GET'])
@api_roles_required('admin')
def api_roles():
    rows = db('SELECT id, code, name, description FROM roles ORDER BY id ASC')
    return jsonify(rows), 200


# 15. [НОВЫЙ v2.0] Изменение роли пользователя (только admin)
@app.route('/api/users/<int:user_id>/role', methods=['PATCH'])
@csrf.exempt
@api_roles_required('admin')
def api_update_user_role(user_id):
    user_row = db(
        'SELECT u.id, u.login, u.role_id, r.code AS role_code '
        'FROM users u JOIN roles r ON u.role_id = r.id WHERE u.id = %s',
        (user_id,),
        one=True,
    )
    if not user_row:
        return jsonify({'error': 'NOT_FOUND', 'message': 'Пользователь не найден'}), 404

    data = request.get_json(silent=True)
    if not data:
        return jsonify({'error': 'BAD_REQUEST', 'message': 'Передайте role или role_id'}), 400

    target_role = None
    if 'role' in data:
        target_role = get_role_by_code(str(data['role']).strip())
    elif 'role_id' in data:
        target_role = db('SELECT * FROM roles WHERE id = %s', (data['role_id'],), one=True)

    if not target_role:
        return jsonify({'error': 'BAD_REQUEST', 'message': 'Указана несуществующая роль'}), 400

    if g.api_actor['user_id'] == user_id and target_role['code'] != 'admin':
        return jsonify({
            'error': 'CONFLICT',
            'message': 'Нельзя понизить собственную роль администратора',
        }), 409

    db('UPDATE users SET role_id = %s WHERE id = %s', (target_role['id'], user_id))
    log_audit(
        'ROLE_CHANGE',
        'user',
        user_id,
        f"Роль пользователя {user_row['login']} изменена: {user_row['role_code']} -> {target_role['code']}",
        user_id=g.api_actor['user_id'],
        user_login=g.api_actor['login'],
    )
    return jsonify({
        'id': user_id,
        'login': user_row['login'],
        'role': target_role['code'],
        'role_name': target_role['name'],
    }), 200


# ==================== АВТОМАТИЧЕСКАЯ ИНИЦИАЛИЗАЦИЯ И МИГРАЦИЯ БД v2.0 ====================


def init_db():
    root_conn = mysql.connector.connect(
        host=app.config['DB_HOST'],
        user=app.config['DB_USER'],
        password=app.config['DB_PASSWORD'],
        port=app.config['DB_PORT'],
    )
    cur = root_conn.cursor()
    cur.execute(
        f"CREATE DATABASE IF NOT EXISTS `{app.config['DB_NAME']}` "
        'CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci'
    )
    root_conn.commit()
    cur.close()
    root_conn.close()

    # 1. Таблица ролей
    db("""
        CREATE TABLE IF NOT EXISTS roles (
          id INT NOT NULL AUTO_INCREMENT,
          code VARCHAR(30) COLLATE utf8mb4_unicode_ci NOT NULL,
          name VARCHAR(100) COLLATE utf8mb4_unicode_ci NOT NULL,
          description VARCHAR(255) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
          PRIMARY KEY (id),
          UNIQUE KEY uq_roles_code (code)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """)

    db("""
        INSERT IGNORE INTO roles (id, code, name, description) VALUES
          (1, 'admin', 'Администратор', 'Полный доступ ко всем разделам ИС, управлению ролями и журналу аудита'),
          (2, 'manager', 'Менеджер', 'Операционная работа с экскурсиями и заявками без удаления и администрирования'),
          (3, 'client', 'Клиент', 'Личный кабинет клиента: оформление и просмотр собственных заявок и профиля')
    """)

    # 2. Таблица пользователей (с автомиграцией со схемы v1.0, если таблица уже существовала)
    db("""
        CREATE TABLE IF NOT EXISTS users (
          id INT NOT NULL AUTO_INCREMENT,
          login VARCHAR(50) COLLATE utf8mb4_unicode_ci NOT NULL,
          password_hash VARCHAR(255) COLLATE utf8mb4_unicode_ci NOT NULL,
          role_id INT NOT NULL,
          created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
          PRIMARY KEY (id),
          UNIQUE KEY uq_users_login (login),
          KEY fk_users_role (role_id),
          CONSTRAINT fk_users_role FOREIGN KEY (role_id)
            REFERENCES roles (id) ON DELETE RESTRICT ON UPDATE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """)

    user_cols = {row['Field'] for row in db('SHOW COLUMNS FROM users')}
    if 'role_id' not in user_cols:
        db('ALTER TABLE users ADD COLUMN role_id INT NULL AFTER password_hash')
        if 'role' in user_cols:
            db('UPDATE users u JOIN roles r ON r.code = u.role SET u.role_id = r.id WHERE u.role_id IS NULL')
        db('UPDATE users SET role_id = 3 WHERE role_id IS NULL')
        db(
            'ALTER TABLE users MODIFY COLUMN role_id INT NOT NULL, '
            'ADD KEY fk_users_role (role_id), '
            'ADD CONSTRAINT fk_users_role FOREIGN KEY (role_id) '
            'REFERENCES roles (id) ON DELETE RESTRICT ON UPDATE CASCADE'
        )
        if 'role' in user_cols:
            db('ALTER TABLE users DROP COLUMN role')
    if 'created_at' not in user_cols:
        db('ALTER TABLE users ADD COLUMN created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP')

    # 3. Таблица клиентов
    db("""
        CREATE TABLE IF NOT EXISTS clients (
          id INT NOT NULL AUTO_INCREMENT,
          name VARCHAR(150) COLLATE utf8mb4_unicode_ci NOT NULL,
          last_name VARCHAR(150) COLLATE utf8mb4_unicode_ci NOT NULL,
          patronymic VARCHAR(150) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
          phone VARCHAR(20) COLLATE utf8mb4_unicode_ci NOT NULL,
          email VARCHAR(100) COLLATE utf8mb4_unicode_ci NOT NULL,
          user_id INT DEFAULT NULL,
          PRIMARY KEY (id),
          UNIQUE KEY uq_clients_email (email),
          KEY fk_clients_user (user_id),
          CONSTRAINT fk_clients_user FOREIGN KEY (user_id)
            REFERENCES users (id) ON DELETE SET NULL ON UPDATE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """)

    # 4. Таблица экскурсий
    db("""
        CREATE TABLE IF NOT EXISTS excursions (
          id INT NOT NULL AUTO_INCREMENT,
          title VARCHAR(150) COLLATE utf8mb4_unicode_ci NOT NULL,
          description TEXT COLLATE utf8mb4_unicode_ci NOT NULL,
          duration_hours DECIMAL(4,1) NOT NULL,
          date_time DATETIME NOT NULL,
          price DECIMAL(10,2) NOT NULL,
          capacity INT NOT NULL,
          image_url VARCHAR(255) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
          PRIMARY KEY (id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """)

    # 5. Таблица заявок
    db("""
        CREATE TABLE IF NOT EXISTS bookings (
          id INT NOT NULL AUTO_INCREMENT,
          user_id INT DEFAULT NULL,
          client_id INT NOT NULL,
          excursion_id INT NOT NULL,
          booking_code VARCHAR(20) COLLATE utf8mb4_unicode_ci NOT NULL,
          seats_count INT NOT NULL,
          total_price DECIMAL(10,2) NOT NULL,
          status VARCHAR(30) COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT 'pending',
          created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
          PRIMARY KEY (id),
          UNIQUE KEY uq_bookings_code (booking_code),
          KEY fk_bookings_user (user_id),
          KEY fk_bookings_client (client_id),
          KEY fk_bookings_excursion (excursion_id),
          CONSTRAINT fk_bookings_client FOREIGN KEY (client_id)
            REFERENCES clients (id) ON DELETE RESTRICT ON UPDATE CASCADE,
          CONSTRAINT fk_bookings_excursion FOREIGN KEY (excursion_id)
            REFERENCES excursions (id) ON DELETE RESTRICT ON UPDATE CASCADE,
          CONSTRAINT fk_bookings_user FOREIGN KEY (user_id)
            REFERENCES users (id) ON DELETE SET NULL ON UPDATE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """)

    # 6. Таблица журнала аудита (v2.0)
    db("""
        CREATE TABLE IF NOT EXISTS audit_logs (
          id INT NOT NULL AUTO_INCREMENT,
          user_id INT DEFAULT NULL,
          user_login VARCHAR(50) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
          action VARCHAR(50) COLLATE utf8mb4_unicode_ci NOT NULL,
          entity_type VARCHAR(50) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
          entity_id INT DEFAULT NULL,
          details TEXT COLLATE utf8mb4_unicode_ci DEFAULT NULL,
          ip_address VARCHAR(45) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
          created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
          PRIMARY KEY (id),
          KEY fk_audit_user (user_id),
          KEY idx_audit_action (action),
          KEY idx_audit_created (created_at),
          CONSTRAINT fk_audit_user FOREIGN KEY (user_id)
            REFERENCES users (id) ON DELETE SET NULL ON UPDATE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """)

    # 7. Таблица истории переходов статусов (v2.0, Модуль № 4)
    db("""
        CREATE TABLE IF NOT EXISTS booking_status_history (
          id INT NOT NULL AUTO_INCREMENT,
          booking_id INT NOT NULL,
          old_status VARCHAR(30) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
          new_status VARCHAR(30) COLLATE utf8mb4_unicode_ci NOT NULL,
          changed_by INT DEFAULT NULL,
          comment VARCHAR(255) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
          changed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
          PRIMARY KEY (id),
          KEY fk_history_booking (booking_id),
          KEY fk_history_user (changed_by),
          CONSTRAINT fk_history_booking FOREIGN KEY (booking_id)
            REFERENCES bookings (id) ON DELETE CASCADE ON UPDATE CASCADE,
          CONSTRAINT fk_history_user FOREIGN KEY (changed_by)
            REFERENCES users (id) ON DELETE SET NULL ON UPDATE CASCADE
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """)

    # Начальное наполнение тестовыми данными (если таблицы пустые)
    if int(db('SELECT COUNT(*) AS c FROM users', one=True)['c']) == 0:
        db(
            'INSERT INTO users (id, login, password_hash, role_id) VALUES '
            "(1, 'admin_elena', %s, 1), (2, 'manager_ivan', %s, 2), (3, 'Anna', %s, 3)",
            (
                generate_password_hash('123'),
                generate_password_hash('111'),
                generate_password_hash('12345'),
            ),
        )
    else:
        # Если мигрировали со старой БД, гарантируем наличие тестового менеджера
        has_manager = db(
            "SELECT u.id FROM users u JOIN roles r ON u.role_id = r.id WHERE r.code = 'manager' LIMIT 1",
            one=True,
        )
        if not has_manager:
            db(
                "INSERT IGNORE INTO users (login, password_hash, role_id) VALUES ('manager_ivan', %s, 2)",
                (generate_password_hash('111'),),
            )

    if int(db('SELECT COUNT(*) AS c FROM clients', one=True)['c']) == 0:
        anna = db("SELECT id FROM users WHERE login = 'Anna'", one=True)
        anna_id = anna['id'] if anna else None
        db(
            'INSERT INTO clients (id, name, last_name, patronymic, phone, email, user_id) VALUES '
            "(1, 'Анна', 'Смирнова', 'Сергеевна', '+7 (999) 123-45-67', 'anna.smirnova@example.com', %s), "
            "(2, 'Иван', 'Петров', 'Иванович', '+7 (999) 234-56-78', 'ivan.petrov@example.com', NULL)",
            (anna_id,),
        )

    if int(db('SELECT COUNT(*) AS c FROM excursions', one=True)['c']) == 0:
        db("""
            INSERT INTO excursions
              (id, title, description, duration_hours, date_time, price, capacity, image_url)
            VALUES
              (1, 'Обзорная по городу',
               'Посетите главные достопримечательности исторического центра города.',
               3.0, '2026-12-25 12:00:00', 1500.00, 15, '/static/uploads/city_tour.jpg'),
              (2, 'Прогулка по каналам',
               'Прогулка по каналам на комфортабельном катере с осмотром мостов.',
               2.5, '2026-12-27 14:00:00', 1800.00, 15, '/static/uploads/canal_tour.jpg'),
              (3, 'Музей-заповедник',
               'Экскурсия по архитектурно-этнографическому комплексу.',
               4.0, '2026-12-29 11:00:00', 2200.00, 20, '/static/uploads/museum.jpg')
        """)

    if int(db('SELECT COUNT(*) AS c FROM bookings', one=True)['c']) == 0:
        db("""
            INSERT INTO bookings
              (id, user_id, client_id, excursion_id, booking_code, seats_count, total_price, status)
            VALUES
              (1, 1, 1, 1, 'BK-1042', 2, 3000.00, 'confirmed'),
              (2, 2, 1, 2, 'BK-1058', 3, 5400.00, 'in_review'),
              (3, NULL, 2, 3, 'BK-1075', 2, 4400.00, 'pending')
        """)

    if int(db('SELECT COUNT(*) AS c FROM booking_status_history', one=True)['c']) == 0:
        db("""
            INSERT INTO booking_status_history (booking_id, old_status, new_status, changed_by, comment)
            SELECT b.id, NULL, b.status, b.user_id, 'Начальный статус при инициализации БД v2.0'
            FROM bookings b
        """)

    if int(db('SELECT COUNT(*) AS c FROM audit_logs', one=True)['c']) == 0:
        db("""
            INSERT INTO audit_logs (user_id, user_login, action, entity_type, entity_id, details, ip_address)
            VALUES (1, 'admin_elena', 'DB_INIT', 'system', NULL,
                    'Автоматическая инициализация БД excursion_bureau (версия v2.0)', '127.0.0.1')
        """)

    print('База данных excursion_bureau (версия v2.0) развёрнута и готова к работе.')


if __name__ == '__main__':
    init_db()
    debug_mode = os.getenv('FLASK_DEBUG', 'true').lower() == 'true'
    app.run(debug=debug_mode)
