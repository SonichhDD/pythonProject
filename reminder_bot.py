import asyncio
import logging
import sqlite3
import datetime
import re
from aiogram import Bot, Dispatcher, Router, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import Command, CommandStart, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from apscheduler.schedulers.asyncio import AsyncIOScheduler
import os

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# ========== КОНФИГУРАЦИЯ ==========
# ⚠️ ВСТАВЬТЕ ВАШ ТОКЕН ЗДЕСЬ ⚠️
BOT_TOKEN = ""

# ⚠️ ID АДМИНИСТРАТОРОВ ⚠️
# Ваш ID:
ADMIN_IDS = []  # Ваш ID добавлен как администратор


# ========== БАЗА ДАННЫХ ==========
class Database:
    def __init__(self):
        self.conn = sqlite3.connect('reminders.db', check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.init_db()

    def init_db(self):
        """Инициализация базы данных с проверкой и обновлением структуры"""
        cursor = self.conn.cursor()

        # Проверяем существование таблицы reminders
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='reminders'")
        table_exists = cursor.fetchone() is not None

        if table_exists:
            # Проверяем существование колонок
            cursor.execute("PRAGMA table_info(reminders)")
            columns = cursor.fetchall()
            column_names = [col[1] for col in columns]

            # Добавляем отсутствующие колонки
            if 'username' not in column_names:
                print("Добавляем колонку 'username' в таблицу reminders")
                cursor.execute("ALTER TABLE reminders ADD COLUMN username TEXT")

            if 'first_name' not in column_names:
                print("Добавляем колонку 'first_name' в таблицу reminders")
                cursor.execute("ALTER TABLE reminders ADD COLUMN first_name TEXT")

            if 'last_name' not in column_names:
                print("Добавляем колонку 'last_name' в таблицу reminders")
                cursor.execute("ALTER TABLE reminders ADD COLUMN last_name TEXT")
        else:
            # Создаем таблицу с нуля
            cursor.execute('''
                CREATE TABLE reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    chat_id INTEGER NOT NULL,
                    username TEXT,
                    first_name TEXT,
                    last_name TEXT,
                    reminder_text TEXT NOT NULL,
                    reminder_time TEXT NOT NULL,
                    repeat_interval TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    is_active INTEGER DEFAULT 1
                )
            ''')

        # Создаем таблицу пользователей, если не существует
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                last_name TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        self.conn.commit()
        logger.info("✅ База данных инициализирована")

    def save_user_info(self, user_id, username, first_name, last_name):
        """Сохранение информации о пользователе"""
        cursor = self.conn.cursor()

        cursor.execute('''
            INSERT OR REPLACE INTO users (user_id, username, first_name, last_name)
            VALUES (?, ?, ?, ?)
        ''', (user_id, username, first_name, last_name))

        self.conn.commit()

    def add_reminder(self, user_id, chat_id, username, first_name, last_name, text, reminder_time,
                     repeat_interval=None):
        """Добавление нового напоминания"""
        # Сначала сохраняем информацию о пользователе
        self.save_user_info(user_id, username, first_name, last_name)

        cursor = self.conn.cursor()

        cursor.execute('''
            INSERT INTO reminders (user_id, chat_id, username, first_name, last_name, reminder_text, reminder_time, repeat_interval)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (user_id, chat_id, username, first_name, last_name, text, reminder_time, repeat_interval))

        self.conn.commit()
        reminder_id = cursor.lastrowid
        return reminder_id

    def get_user_reminders(self, user_id):
        """Получение всех напоминаний пользователя"""
        cursor = self.conn.cursor()

        cursor.execute('''
            SELECT * FROM reminders 
            WHERE user_id = ? AND is_active = 1
            ORDER BY reminder_time
        ''', (user_id,))

        return cursor.fetchall()

    def get_all_active_reminders(self):
        """Получение ВСЕХ активных напоминаний (для администратора)"""
        cursor = self.conn.cursor()

        cursor.execute('''
            SELECT * FROM reminders 
            WHERE is_active = 1
            ORDER BY reminder_time
        ''')

        return cursor.fetchall()

    def get_all_users_with_reminders(self):
        """Получение всех пользователей с активными напоминаниями"""
        cursor = self.conn.cursor()

        cursor.execute('''
            SELECT DISTINCT 
                user_id,
                username,
                first_name,
                last_name,
                COUNT(*) as reminder_count
            FROM reminders 
            WHERE is_active = 1
            GROUP BY user_id
            ORDER BY reminder_count DESC
        ''')

        return cursor.fetchall()

    def get_user_info(self, user_id):
        """Получение информации о пользователе"""
        cursor = self.conn.cursor()

        cursor.execute('''
            SELECT * FROM users 
            WHERE user_id = ?
        ''', (user_id,))

        return cursor.fetchone()

    def get_due_reminders(self):
        """Получение напоминаний, которые должны сработать"""
        cursor = self.conn.cursor()

        current_time = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')

        cursor.execute('''
            SELECT * FROM reminders 
            WHERE reminder_time <= ? AND is_active = 1
        ''', (current_time,))

        return cursor.fetchall()

    def delete_reminder(self, reminder_id, user_id):
        """Удаление напоминания"""
        cursor = self.conn.cursor()

        cursor.execute('''
            DELETE FROM reminders 
            WHERE id = ? AND user_id = ?
        ''', (reminder_id, user_id))

        deleted = cursor.rowcount > 0
        self.conn.commit()
        return deleted

    def deactivate_reminder(self, reminder_id):
        """Деактивация напоминания"""
        cursor = self.conn.cursor()

        cursor.execute('''
            UPDATE reminders 
            SET is_active = 0 
            WHERE id = ?
        ''', (reminder_id,))

        self.conn.commit()

    def get_statistics(self):
        """Получение статистики"""
        cursor = self.conn.cursor()

        # Общая статистика
        cursor.execute('''
            SELECT 
                COUNT(*) as total_reminders,
                COUNT(DISTINCT user_id) as total_users,
                SUM(CASE WHEN is_active = 1 THEN 1 ELSE 0 END) as active_reminders
            FROM reminders
        ''')

        stats = cursor.fetchone()

        # Статистика по сегодняшним напоминаниям
        today = datetime.datetime.now().strftime('%Y-%m-%d')
        tomorrow = (datetime.datetime.now() + datetime.timedelta(days=1)).strftime('%Y-%m-%d')

        cursor.execute('''
            SELECT COUNT(*) as today_reminders
            FROM reminders 
            WHERE reminder_time >= ? AND reminder_time < ? AND is_active = 1
        ''', (today, tomorrow))

        today_stats = cursor.fetchone()

        return {
            'total_reminders': stats['total_reminders'] or 0,
            'total_users': stats['total_users'] or 0,
            'active_reminders': stats['active_reminders'] or 0,
            'today_reminders': today_stats['today_reminders'] or 0
        }

    def close(self):
        """Закрытие соединения с БД"""
        self.conn.close()


# Инициализация БД
db = Database()


# ========== СОСТОЯНИЯ FSM ==========
class ReminderState(StatesGroup):
    waiting_for_text = State()
    waiting_for_time = State()


# ========== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ==========
def parse_time_input_simple(time_str):
    """ПРОСТОЙ парсер времени"""
    time_str = time_str.lower().strip()
    now = datetime.datetime.now()

    print(f"DEBUG: Пытаемся распарсить: '{time_str}'")

    try:
        # 1. Формат "HH:MM" (21:12, 15:30, 9:30)
        if ':' in time_str:
            parts = time_str.split(':')
            if len(parts) == 2:
                try:
                    hour = int(parts[0])
                    minute = int(parts[1])

                    if 0 <= hour <= 23 and 0 <= minute <= 59:
                        # Создаем время на сегодня
                        reminder_time = now.replace(hour=hour, minute=minute, second=0, microsecond=0)

                        # Если время уже прошло сегодня, переносим на завтра
                        if reminder_time <= now:
                            reminder_time += datetime.timedelta(days=1)

                        print(f"DEBUG: Распарсено как HH:MM: {reminder_time}")
                        return reminder_time
                except ValueError:
                    pass

        # 2. Просто число - интерпретируем как минуты
        if re.match(r'^\d+$', time_str):
            minutes = int(time_str)
            reminder_time = now + datetime.timedelta(minutes=minutes)
            print(f"DEBUG: Распарсено число как минуты: {reminder_time}")
            return reminder_time

        # 3. Формат "через X минут"
        if 'минут' in time_str or 'минуту' in time_str:
            match = re.search(r'(\d+)', time_str)
            if match:
                minutes = int(match.group(1))
                reminder_time = now + datetime.timedelta(minutes=minutes)
                print(f"DEBUG: Распарсено как 'через X минут': {reminder_time}")
                return reminder_time

        # 4. Формат "через X часов"
        if 'час' in time_str:
            match = re.search(r'(\d+)', time_str)
            if match:
                hours = int(match.group(1))
                reminder_time = now + datetime.timedelta(hours=hours)
                print(f"DEBUG: Распарсено как 'через X часов': {reminder_time}")
                return reminder_time

        # 5. Формат "через X дней"
        if 'день' in time_str or 'дней' in time_str or 'дня' in time_str:
            match = re.search(r'(\d+)', time_str)
            if match:
                days = int(match.group(1))
                reminder_time = now + datetime.timedelta(days=days)
                print(f"DEBUG: Распарсено как 'через X дней': {reminder_time}")
                return reminder_time

        # 6. Формат "завтра в HH:MM"
        if 'завтра' in time_str:
            match = re.search(r'(\d{1,2}):(\d{2})', time_str)
            if match:
                hour = int(match.group(1))
                minute = int(match.group(2))
                if 0 <= hour <= 23 and 0 <= minute <= 59:
                    reminder_time = now + datetime.timedelta(days=1)
                    reminder_time = reminder_time.replace(hour=hour, minute=minute, second=0, microsecond=0)
                    print(f"DEBUG: Распарсено как 'завтра в HH:MM': {reminder_time}")
                    return reminder_time

    except Exception as e:
        print(f"DEBUG: Ошибка при парсинге '{time_str}': {e}")
        return None

    print(f"DEBUG: Не удалось распарсить: '{time_str}'")
    return None


def is_admin(user_id: int) -> bool:
    """Проверка, является ли пользователь администратором"""
    return user_id in ADMIN_IDS


# ========== ОБРАБОТЧИКИ КОМАНД ==========
router = Router()


# Команда /start
@router.message(CommandStart())
async def cmd_start(message: Message):
    user = message.from_user

    # Сохраняем информацию о пользователе
    db.save_user_info(
        user_id=user.id,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name
    )

    welcome_text = f"👋 <b>Привет, {user.first_name or user.username or 'друг'}!</b>\n\n"

    if is_admin(user.id):
        welcome_text += "⚡ <b>Вы вошли как администратор!</b>\n\n"
        welcome_text += "📋 <b>Доступные команды:</b>\n"
        welcome_text += "/new - создать напоминание\n"
        welcome_text += "/list - мои напоминания\n"
        welcome_text += "/delete [номер] - удалить напоминание\n"
        welcome_text += "/admin - панель администратора\n"
        welcome_text += "/stats - статистика\n"
        welcome_text += "/all - все напоминания\n"
        welcome_text += "/users - все пользователи\n"
        welcome_text += "/help - помощь"
    else:
        welcome_text += "📋 <b>Доступные команды:</b>\n"
        welcome_text += "/new - создать напоминание\n"
        welcome_text += "/list - мои напоминания\n"
        welcome_text += "/delete [номер] - удалить напоминание\n"
        welcome_text += "/help - помощь\n\n"

    welcome_text += "\n⏰ <b>Примеры форматов времени:</b>\n"
    welcome_text += "• 15:30\n"
    welcome_text += "• 21:12\n"
    welcome_text += "• через 2 часа\n"
    welcome_text += "• через 30 минут\n"
    welcome_text += "• 30 (через 30 минут)\n"
    welcome_text += "• завтра в 10:00"

    await message.answer(welcome_text)


# Команда /help
@router.message(Command("help"))
async def cmd_help(message: Message):
    user = message.from_user

    help_text = "📋 <b>Как пользоваться ботом:</b>\n\n"

    if is_admin(user.id):
        help_text += "⚡ <b>Команды администратора:</b>\n"
        help_text += "• /admin - панель управления\n"
        help_text += "• /stats - статистика бота\n"
        help_text += "• /all - все напоминания\n"
        help_text += "• /users - все пользователи\n"
        help_text += "• /user [ID] - напоминания пользователя\n\n"

    help_text += "<b>Основные команды:</b>\n"
    help_text += "1. <b>Создать напоминание:</b>\n"
    help_text += "   • Нажмите /new\n"
    help_text += "   • Введите текст напоминания\n"
    help_text += "   • Введите время\n\n"

    help_text += "2. <b>Форматы времени:</b>\n"
    help_text += "   • <code>15:30</code> - сегодня в 15:30\n"
    help_text += "   • <code>21:12</code> - сегодня в 21:12\n"
    help_text += "   • <code>через 2 часа</code>\n"
    help_text += "   • <code>через 30 минут</code>\n"
    help_text += "   • <code>30</code> - через 30 минут\n"
    help_text += "   • <code>завтра в 10:00</code>\n\n"

    help_text += "3. <b>Другие команды:</b>\n"
    help_text += "   • /list - мои напоминания\n"
    help_text += "   • /delete [номер] - удалить напоминание\n"
    help_text += "   • /help - эта справка"

    await message.answer(help_text)


# ========== КОМАНДЫ ДЛЯ ВСЕХ ПОЛЬЗОВАТЕЛЕЙ ==========

# Команда /new
@router.message(Command("new"))
async def cmd_new(message: Message, state: FSMContext):
    await state.set_state(ReminderState.waiting_for_text)
    await message.answer("📝 <b>Введите текст напоминания:</b>\n\n<i>Например: Позвонить маме, Купить продукты</i>")


# Получение текста напоминания
@router.message(ReminderState.waiting_for_text)
async def process_text(message: Message, state: FSMContext):
    if len(message.text) > 500:
        await message.answer("❌ Текст слишком длинный (максимум 500 символов). Введите короче:")
        return

    await state.update_data(text=message.text)
    await state.set_state(ReminderState.waiting_for_time)

    await message.answer(
        f"📝 <b>Текст:</b> {message.text}\n\n"
        "⏰ <b>Теперь введите время напоминания:</b>\n"
        "<i>Просто укажите время одним из способов:\n"
        "• 15:30\n"
        "• 21:12\n"
        "• через 2 часа\n"
        "• через 30 минут\n"
        "• 30\n"
        "• завтра в 10:00</i>"
    )


# Обработка времени
@router.message(ReminderState.waiting_for_time)
async def process_time(message: Message, state: FSMContext):
    time_input = message.text.strip()
    print(f"DEBUG: Получен ввод времени: '{time_input}' от пользователя {message.from_user.id}")

    # Парсим время
    reminder_time = parse_time_input_simple(time_input)

    if not reminder_time:
        await message.answer(
            "❌ <b>Не удалось распознать время!</b>\n\n"
            "Пожалуйста, введите время в одном из форматов:\n"
            "• <b>15:30</b> (сегодня в 15:30)\n"
            "• <b>21:12</b> (сегодня в 21:12)\n"
            "• <b>через 2 часа</b>\n"
            "• <b>через 30 минут</b>\n"
            "• <b>30</b> (через 30 минут)\n"
            "• <b>завтра в 10:00</b>"
        )
        return

    # Проверяем, что время не в прошлом
    if reminder_time < datetime.datetime.now():
        await message.answer(
            "❌ <b>Время уже прошло!</b>\n"
            "Пожалуйста, укажите время в будущем."
        )
        return

    # Получаем текст из состояния
    data = await state.get_data()
    reminder_text = data.get('text')

    print(f"DEBUG: Создаем напоминание: текст='{reminder_text}', время={reminder_time}")

    # Добавляем в БД
    try:
        reminder_id = db.add_reminder(
            user_id=message.from_user.id,
            chat_id=message.chat.id,
            username=message.from_user.username,
            first_name=message.from_user.first_name,
            last_name=message.from_user.last_name,
            text=reminder_text,
            reminder_time=reminder_time.strftime('%Y-%m-%d %H:%M'),
            repeat_interval=None
        )

        await state.clear()

        await message.answer(
            f"✅ <b>Напоминание создано!</b>\n\n"
            f"📝 <b>Текст:</b> {reminder_text}\n"
            f"⏰ <b>Время:</b> {reminder_time.strftime('%d.%m.%Y %H:%M')}\n"
            f"🆔 <b>ID:</b> <code>{reminder_id}</code>\n\n"
            f"<i>Напоминание придет в указанное время.</i>"
        )

        print(f"DEBUG: Напоминание успешно создано с ID {reminder_id}")

    except Exception as e:
        print(f"ERROR: Ошибка при создании напоминания: {e}")
        await message.answer(
            f"❌ <b>Ошибка при создании напоминания!</b>\n\n"
            f"Пожалуйста, попробуйте еще раз.\n"
            f"Ошибка: {str(e)}"
        )


# Команда /list
@router.message(Command("list"))
async def cmd_list(message: Message):
    reminders = db.get_user_reminders(message.from_user.id)

    if not reminders:
        await message.answer("📭 <b>У вас нет активных напоминаний</b>")
        return

    response = "📋 <b>Ваши напоминания:</b>\n\n"

    for reminder in reminders:
        time_obj = datetime.datetime.strptime(reminder['reminder_time'], '%Y-%m-%d %H:%M')

        response += (
            f"🆔 <code>{reminder['id']}</code>\n"
            f"📝 {reminder['reminder_text'][:50]}{'...' if len(reminder['reminder_text']) > 50 else ''}\n"
            f"⏰ {time_obj.strftime('%d.%m.%Y %H:%M')}\n"
            f"⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯\n"
        )

    response += f"\n📊 <b>Всего:</b> {len(reminders)} напоминаний"
    response += "\n✏️ <b>Для удаления:</b> <code>/delete [ID]</code>"

    await message.answer(response)


# Команда /delete
@router.message(Command("delete"))
async def cmd_delete(message: Message, command: CommandObject):
    user = message.from_user

    if not command.args:
        await message.answer("❌ <b>Укажите ID напоминания:</b>\n<code>/delete [ID]</code>")
        return

    try:
        reminder_id = int(command.args)

        # Удаляем напоминание
        deleted = db.delete_reminder(reminder_id, user.id)

        if deleted:
            await message.answer(f"✅ <b>Напоминание #{reminder_id} удалено</b>")
        else:
            await message.answer("❌ <b>Напоминание не найдено или у вас нет прав для удаления</b>")

    except ValueError:
        await message.answer("❌ <b>Неверный ID.</b> Используйте числовой ID")
    except Exception as e:
        logger.error(f"Ошибка при удалении: {e}")
        await message.answer(f"❌ <b>Ошибка:</b> {str(e)}")


# ========== КОМАНДЫ АДМИНИСТРАТОРА ==========

# Команда /admin - панель администратора
@router.message(Command("admin"))
async def cmd_admin(message: Message):
    user = message.from_user

    if not is_admin(user.id):
        await message.answer("❌ <b>У вас нет прав администратора</b>")
        return

    await message.answer(
        f"⚡ <b>Панель администратора</b>\n\n"
        f"🆔 Ваш ID: <code>{user.id}</code>\n\n"
        f"📋 <b>Доступные команды:</b>\n"
        f"• /stats - статистика бота\n"
        f"• /all - все напоминания\n"
        f"• /users - все пользователи\n"
        f"• /user [ID] - напоминания пользователя\n\n"
        f"<i>Просто отправьте команду.</i>"
    )


# Команда /stats - статистика
@router.message(Command("stats"))
async def cmd_stats(message: Message):
    user = message.from_user

    if not is_admin(user.id):
        await message.answer("❌ <b>У вас нет прав администратора</b>")
        return

    stats = db.get_statistics()

    response = (
        "📊 <b>Статистика бота:</b>\n\n"
        f"👥 <b>Пользователей:</b> {stats['total_users']}\n"
        f"📝 <b>Всего напоминаний:</b> {stats['total_reminders']}\n"
        f"✅ <b>Активных напоминаний:</b> {stats['active_reminders']}\n"
        f"📅 <b>Напоминаний на сегодня:</b> {stats['today_reminders']}\n\n"
        f"<i>Последнее обновление: {datetime.datetime.now().strftime('%d.%m.%Y %H:%M')}</i>"
    )

    await message.answer(response)


# Команда /all - все напоминания
@router.message(Command("all"))
async def cmd_all(message: Message):
    user = message.from_user

    if not is_admin(user.id):
        await message.answer("❌ <b>У вас нет прав администратора</b>")
        return

    reminders = db.get_all_active_reminders()

    if not reminders:
        await message.answer("📭 <b>Нет активных напоминаний</b>")
        return

    # Ограничим вывод 10 напоминаниями
    reminders_to_show = reminders[:10]

    response = "📋 <b>Все активные напоминания (первые 10):</b>\n\n"

    for reminder in reminders_to_show:
        time_obj = datetime.datetime.strptime(reminder['reminder_time'], '%Y-%m-%d %H:%M')

        # Формируем имя пользователя
        if reminder['username']:
            user_display = f"@{reminder['username']}"
        elif reminder['first_name']:
            user_display = reminder['first_name']
            if reminder['last_name']:
                user_display += f" {reminder['last_name']}"
        else:
            user_display = f"ID: {reminder['user_id']}"

        response += (
            f"🆔 <code>{reminder['id']}</code>\n"
            f"👤 {user_display}\n"
            f"📝 {reminder['reminder_text'][:30]}{'...' if len(reminder['reminder_text']) > 30 else ''}\n"
            f"⏰ {time_obj.strftime('%d.%m.%Y %H:%M')}\n"
            f"⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯\n"
        )

    if len(reminders) > 10:
        response += f"\n📊 <b>И еще {len(reminders) - 10} напоминаний...</b>"
    else:
        response += f"\n📊 <b>Всего:</b> {len(reminders)} напоминаний"

    await message.answer(response)


# Команда /users - все пользователи
@router.message(Command("users"))
async def cmd_users(message: Message):
    user = message.from_user

    if not is_admin(user.id):
        await message.answer("❌ <b>У вас нет прав администратора</b>")
        return

    users = db.get_all_users_with_reminders()

    if not users:
        await message.answer("👥 <b>Нет пользователей с активными напоминаниями</b>")
        return

    response = "👥 <b>Пользователи с активными напоминаниями:</b>\n\n"

    for user_data in users:
        # Формируем имя пользователя
        if user_data['username']:
            user_display = f"@{user_data['username']}"
        elif user_data['first_name']:
            user_display = user_data['first_name']
            if user_data['last_name']:
                user_display += f" {user_data['last_name']}"
        else:
            user_display = f"ID: {user_data['user_id']}"

        response += (
            f"👤 <b>{user_display}</b>\n"
            f"🆔 ID: <code>{user_data['user_id']}</code>\n"
            f"📝 Напоминаний: {user_data['reminder_count']}\n"
            f"⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯\n"
        )

    response += f"\n📊 <b>Всего:</b> {len(users)} пользователей"

    await message.answer(response)


# Команда /user - напоминания конкретного пользователя
@router.message(Command("user"))
async def cmd_user(message: Message, command: CommandObject):
    user = message.from_user

    if not is_admin(user.id):
        await message.answer("❌ <b>У вас нет прав администратора</b>")
        return

    if not command.args:
        await message.answer(
            "❌ <b>Укажите ID пользователя:</b>\n<code>/user [ID]</code>\n\nПример: <code>/user 123456789</code>")
        return

    try:
        target_user_id = int(command.args)

        # Получаем информацию о пользователе
        user_info = db.get_user_info(target_user_id)

        # Получаем напоминания пользователя
        reminders = db.get_user_reminders(target_user_id)

        if not reminders:
            if user_info:
                # Формируем имя пользователя
                if user_info['username']:
                    user_display = f"@{user_info['username']}"
                elif user_info['first_name']:
                    user_display = user_info['first_name']
                    if user_info['last_name']:
                        user_display += f" {user_info['last_name']}"
                else:
                    user_display = f"ID: {target_user_id}"
            else:
                user_display = f"ID: {target_user_id}"

            await message.answer(f"📭 <b>У пользователя {user_display} нет активных напоминаний</b>")
            return

        # Формируем имя пользователя
        if user_info:
            if user_info['username']:
                user_display = f"@{user_info['username']}"
            elif user_info['first_name']:
                user_display = user_info['first_name']
                if user_info['last_name']:
                    user_display += f" {user_info['last_name']}"
            else:
                user_display = f"ID: {target_user_id}"
        else:
            user_display = f"ID: {target_user_id}"

        response = f"📋 <b>Напоминания пользователя {user_display}:</b>\n\n"

        for reminder in reminders:
            time_obj = datetime.datetime.strptime(reminder['reminder_time'], '%Y-%m-%d %H:%M')

            response += (
                f"🆔 <code>{reminder['id']}</code>\n"
                f"📝 {reminder['reminder_text'][:50]}{'...' if len(reminder['reminder_text']) > 50 else ''}\n"
                f"⏰ {time_obj.strftime('%d.%m.%Y %H:%M')}\n"
                f"⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯\n"
            )

        response += f"\n📊 <b>Всего:</b> {len(reminders)} напоминаний"

        await message.answer(response)

    except ValueError:
        await message.answer(
            "❌ <b>Неверный ID пользователя.</b> Используйте числовой ID\n\nПример: <code>/user 123456789</code>")
    except Exception as e:
        logger.error(f"Ошибка при получении напоминаний пользователя: {e}")
        await message.answer(f"❌ <b>Ошибка:</b> {str(e)}")


# ========== ПЛАНИРОВЩИК ==========
scheduler = AsyncIOScheduler()


async def check_and_send_reminders(bot: Bot):
    """Проверяет и отправляет напоминания"""
    try:
        reminders = db.get_due_reminders()

        for reminder in reminders:
            try:
                # Форматируем время для отображения
                time_obj = datetime.datetime.strptime(reminder['reminder_time'], '%Y-%m-%d %H:%M')

                # Отправляем напоминание
                await bot.send_message(
                    chat_id=reminder['chat_id'],
                    text=f"⏰ <b>Напоминание!</b>\n\n"
                         f"📝 {reminder['reminder_text']}\n"
                         f"🕐 Запланировано на: {time_obj.strftime('%d.%m.%Y %H:%M')}"
                )

                # Деактивируем напоминание (если оно не повторяется)
                db.deactivate_reminder(reminder['id'])

                logger.info(f"Отправлено напоминание {reminder['id']} пользователю {reminder['user_id']}")

            except Exception as e:
                logger.error(f"Ошибка отправки напоминания {reminder['id']}: {e}")

    except Exception as e:
        logger.error(f"Ошибка проверки напоминаний: {e}")


async def start_scheduler(bot: Bot):
    """Запускает планировщик"""
    scheduler.add_job(
        check_and_send_reminders,
        'interval',
        minutes=1,
        args=[bot]
    )
    scheduler.start()
    logger.info("✅ Планировщик запущен (проверка каждую минуту)")


# ========== ОСНОВНОЙ КОД ==========
async def main():
    """Основная функция запуска бота"""

    print("=" * 60)
    print("🤖 БОТ-НАПОМИНАЛКА С АДМИН-ПАНЕЛЬЮ")
    print("=" * 60)
    print(f"✅ Токен установлен")
    print(f"✅ База данных подключена")
    print(f"✅ Планировщик готов")
    print(f"👑 Администратор: ID {ADMIN_IDS[0]}")
    print("=" * 60)
    print("📱 Перейдите в Telegram и найдите своего бота")
    print("👉 Напишите /start чтобы начать")
    print("👉 Для администратора доступна команда /admin")
    print("=" * 60)

    # Инициализация бота
    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML)
    )
    dp = Dispatcher()

    # Подключаем роутер
    dp.include_router(router)

    try:
        # Запускаем планировщик напоминаний
        asyncio.create_task(start_scheduler(bot))

        # Запускаем бота
        await dp.start_polling(bot)

    except KeyboardInterrupt:
        print("\n🛑 Бот остановлен пользователем")
    except Exception as e:
        print(f"❌ Критическая ошибка: {e}")
        import traceback
        traceback.print_exc()
    finally:
        # Закрываем соединения
        await bot.session.close()
        db.close()
        scheduler.shutdown()


if __name__ == "__main__":
    asyncio.run(main())