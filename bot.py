import asyncio
import logging
import os
from typing import List, Dict, Optional
import re

from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton
from telethon import TelegramClient
from telethon.tl.types import Channel, MessageReactions
from telethon.errors import UsernameNotOccupiedError, FloodWaitError

from config import BOT_TOKEN, API_ID, API_HASH, MAX_POSTS_TO_ANALYZE, MAX_POSTS_TO_RETURN

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Инициализация бота и диспетчера
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# Инициализация Telegram клиента для работы с API (отдельный от бота)
# Используем полный путь к файлу сессии в папке проекта
session_path = os.path.join(os.path.dirname(__file__), 'user_session')
client = TelegramClient(session_path, API_ID, API_HASH)

class GroupAnalyzer:
    """Класс для анализа постов в публичных группах Telegram"""
    
    def __init__(self):
        self.client = client
    
    async def get_group_info(self, group_link: str) -> Optional[Channel]:
        """Получает информацию о группе по ссылке"""
        try:
            # Извлекаем username из ссылки
            username = self._extract_username(group_link)
            if not username:
                return None
            
            # Получаем информацию о группе
            entity = await self.client.get_entity(username)
            if isinstance(entity, Channel):
                return entity
            return None
            
        except UsernameNotOccupiedError:
            logger.error(f"Группа {group_link} не найдена")
            return None
        except Exception as e:
            logger.error(f"Ошибка при получении информации о группе: {e}")
            return None
    
    def _extract_username(self, link: str) -> Optional[str]:
        """Извлекает username из ссылки на группу"""
        # Поддерживаемые форматы ссылок
        patterns = [
            r't\.me/([a-zA-Z0-9_]+)',
            r'telegram\.me/([a-zA-Z0-9_]+)',
            r'@([a-zA-Z0-9_]+)'
        ]
        
        for pattern in patterns:
            match = re.search(pattern, link)
            if match:
                return match.group(1)
        return None
    
    async def get_top_posts(self, group_entity: Channel, count: int = 10, sort_by: str = 'reactions', progress_message=None) -> List[Dict]:
        """Получает топ постов с наибольшим количеством реакций или просмотров за всю историю канала"""
        try:
            posts_data = []
            analyzed_count = 0
            last_progress_update = 0
            
            # Получаем сообщения из группы (без ограничения по количеству)
            async for message in self.client.iter_messages(group_entity):
                analyzed_count += 1
                
                # Обновляем прогресс в чате каждые 1%
                progress_percent = int((analyzed_count / MAX_POSTS_TO_ANALYZE) * 100)
                if (progress_percent >= last_progress_update + 1 and progress_percent <= 100) or analyzed_count % 1000 == 0:
                    if progress_message:
                        sort_type_text = "по реакциям" if sort_by == 'reactions' else "по просмотрам"
                        progress_text = f"📊 Анализирую группу '{group_entity.title}' {sort_type_text}...\n"
                        progress_text += f"⏳ Прогресс: {progress_percent}% ({analyzed_count}/{MAX_POSTS_TO_ANALYZE})\n"
                        progress_text += f"📈 Найдено постов: {len(posts_data)}"
                        
                        try:
                            await progress_message.edit_text(progress_text)
                        except Exception as e:
                            logger.warning(f"Не удалось обновить прогресс: {e}")
                    
                    last_progress_update = progress_percent
                    logger.info(f"Прогресс: {progress_percent}% - проанализировано {analyzed_count} сообщений, найдено {len(posts_data)} постов")
                
                post_data = {
                    'message_id': message.id,
                    'text': message.text or 'Медиа сообщение',
                    'date': message.date,
                    'link': f"https://t.me/{group_entity.username}/{message.id}" if group_entity.username else f"https://t.me/c/{group_entity.id}/{message.id}",
                    'views': getattr(message, 'views', 0) or 0,
                    'reactions_count': 0,
                    'reactions': ""
                }
                
                # Обрабатываем реакции если они есть
                if message.reactions:
                    total_reactions = self._count_total_reactions(message.reactions)
                    post_data['reactions_count'] = total_reactions
                    post_data['reactions'] = self._format_reactions(message.reactions)
                
                # Добавляем пост если есть либо реакции, либо просмотры
                if post_data['reactions_count'] > 0 or post_data['views'] > 0:
                    posts_data.append(post_data)
                
                # Ограничиваем количество анализируемых сообщений для производительности
                if analyzed_count >= MAX_POSTS_TO_ANALYZE:
                    logger.info(f"Достигнуто ограничение анализа: {analyzed_count} сообщений")
                    break
            
            # Финальное обновление прогресса
            if progress_message:
                sort_type_text = "по реакциям" if sort_by == 'reactions' else "по просмотрам"
                final_text = f"✅ Анализ завершен!\n"
                final_text += f"📊 Проанализировано: {analyzed_count} сообщений\n"
                final_text += f"📈 Найдено постов: {len(posts_data)}\n"
                final_text += f"🔄 Сортирую {sort_type_text}..."
                
                try:
                    await progress_message.edit_text(final_text)
                except Exception as e:
                    logger.warning(f"Не удалось обновить финальный прогресс: {e}")
            
            logger.info(f"Всего проанализировано {analyzed_count} сообщений, найдено {len(posts_data)} с реакциями/просмотрами")
            
            # Сортируем по выбранному критерию
            if sort_by == 'views':
                posts_data.sort(key=lambda x: x['views'], reverse=True)
            else:  # по умолчанию по реакциям
                posts_data.sort(key=lambda x: x['reactions_count'], reverse=True)
            
            return posts_data[:count]
            
        except FloodWaitError as e:
            logger.error(f"Превышен лимит запросов. Ожидание {e.seconds} секунд")
            return []
        except Exception as e:
            logger.error(f"Ошибка при получении постов: {e}")
            return []
    
    def _count_total_reactions(self, reactions: MessageReactions) -> int:
        """Подсчитывает общее количество реакций"""
        if not reactions.results:
            return 0
        
        total = 0
        for reaction in reactions.results:
            total += reaction.count
        return total
    
    def _format_reactions(self, reactions: MessageReactions) -> str:
        """Форматирует реакции для отображения"""
        if not reactions.results:
            return ""
        
        reaction_texts = []
        for reaction in reactions.results:
            # Получаем эмодзи реакции
            if hasattr(reaction.reaction, 'emoji'):
                emoji = reaction.reaction.emoji
            elif hasattr(reaction.reaction, 'document_id'):
                emoji = "🎭"  # Кастомная реакция
            else:
                # Если это объект, извлекаем эмодзи из строкового представления
                reaction_str = str(reaction.reaction)
                if 'emoticon=' in reaction_str:
                    # Извлекаем эмодзи из строки типа "ReactionEmoji(emoticon='❤️')"
                    import re
                    match = re.search(r"emoticon='([^']+)'", reaction_str)
                    if match:
                        emoji = match.group(1)
                    else:
                        emoji = "❓"
                else:
                    emoji = "❓"
            
            reaction_texts.append(f"'{emoji}': {reaction.count}")
        
        return ", ".join(reaction_texts)

# Создаем экземпляр анализатора
analyzer = GroupAnalyzer()

@dp.message(Command("start"))
async def cmd_start(message: Message):
    """Обработчик команды /start"""
    welcome_text = """
🤖 <b>Telegram Group Analyzer Bot</b>

Я помогу вам найти самые популярные посты в публичных группах Telegram за ВСЮ ИСТОРИЮ канала!

<b>Как использовать:</b>
1. Отправьте ссылку на публичную группу
2. Укажите количество постов (по умолчанию 5)
3. Выберите тип анализа: реакции или просмотры
4. Получите топ постов за всю историю канала

<b>Формат запроса:</b>
<code>ссылка_на_группу количество_постов тип_анализа</code>

<b>Типы анализа:</b>
• <code>reactions</code> - по количеству реакций (по умолчанию)
• <code>views</code> - по количеству просмотров

<b>Примеры:</b>
• <code>@durov 10 reactions</code> - топ 10 постов по реакциям за всю историю
• <code>@durov 5 views</code> - топ 5 постов по просмотрам за всю историю
• <code>@durov</code> - топ 5 постов по реакциям (по умолчанию)

<b>⚠️ Важно:</b>
• Анализ идет по ВСЕЙ ИСТОРИИ канала
• Для больших каналов анализ может занять несколько минут
• Работает только с публичными группами

<b>Поддерживаемые форматы ссылок:</b>
• https://t.me/groupname
• @groupname
• telegram.me/groupname

<b>Команды:</b>
/start - Показать это сообщение
/help - Справка по использованию
    """
    
    await message.answer(welcome_text, parse_mode="HTML")

@dp.message(Command("help"))
async def cmd_help(message: Message):
    """Обработчик команды /help"""
    help_text = """
📖 <b>Справка по использованию</b>

<b>Формат запроса:</b>
<code>ссылка_на_группу количество_постов тип_анализа</code>

<b>Типы анализа:</b>
• <code>reactions</code> - сортировка по количеству реакций (по умолчанию)
• <code>views</code> - сортировка по количеству просмотров

<b>Примеры:</b>
• <code>@durov 10 reactions</code> - топ 10 постов по реакциям за всю историю
• <code>@durov 5 views</code> - топ 5 постов по просмотрам за всю историю
• <code>https://t.me/durov 5</code> - топ 5 постов по реакциям за всю историю
• <code>@durov</code> - топ 5 постов по реакциям (по умолчанию)

<b>⚠️ Важно:</b>
• Анализ идет по ВСЕЙ ИСТОРИИ канала
• Для больших каналов анализ может занять несколько минут
• Максимум постов для возврата: {max_return}
• Работает только с публичными группами

<b>Поддерживаемые форматы ссылок:</b>
• https://t.me/groupname
• @groupname
• telegram.me/groupname
    """.format(max_return=MAX_POSTS_TO_RETURN)
    
    await message.answer(help_text, parse_mode="HTML")

@dp.message(F.text)
async def process_group_link(message: Message):
    """Обработчик текстовых сообщений с ссылками на группы"""
    try:
        # Парсим сообщение
        parts = message.text.strip().split()
        if not parts:
            await message.answer("❌ Пожалуйста, отправьте ссылку на публичную группу")
            return
        
        group_link = parts[0]
        count = 5  # По умолчанию
        sort_by = 'reactions'  # По умолчанию по реакциям
        
        # Проверяем, указано ли количество постов
        if len(parts) > 1:
            try:
                count = int(parts[1])
                if count <= 0:
                    await message.answer("❌ Количество постов должно быть положительным числом")
                    return
                if count > MAX_POSTS_TO_RETURN:
                    count = MAX_POSTS_TO_RETURN
                    await message.answer(f"⚠️ Количество постов ограничено до {MAX_POSTS_TO_RETURN}")
            except ValueError:
                await message.answer("❌ Неверный формат количества постов. Используйте число")
                return
        
        # Проверяем, указан ли тип анализа
        if len(parts) > 2:
            sort_type = parts[2].lower()
            if sort_type in ['reactions', 'views']:
                sort_by = sort_type
            else:
                await message.answer("❌ Неверный тип анализа. Используйте 'reactions' или 'views'")
                return
        
        # Отправляем сообщение о начале анализа
        processing_msg = await message.answer("🔍 Анализирую группу... Это может занять некоторое время")
        
        # Получаем информацию о группе
        group_entity = await analyzer.get_group_info(group_link)
        if not group_entity:
            await processing_msg.edit_text("❌ Группа не найдена или недоступна. Убедитесь, что группа публичная и ссылка корректна")
            return
        
        # Обновляем статус
        sort_type_text = "по реакциям" if sort_by == 'reactions' else "по просмотрам"
        await processing_msg.edit_text(f"📊 Анализирую ВСЮ ИСТОРИЮ группы '{group_entity.title}' {sort_type_text}...\n⏳ Это может занять несколько минут для больших каналов")
        
        # Получаем топ посты с отображением прогресса
        top_posts = await analyzer.get_top_posts(group_entity, count, sort_by, processing_msg)
        
        if not top_posts:
            await processing_msg.edit_text("❌ Не удалось получить посты или в группе нет сообщений с реакциями/просмотрами")
            return
        
        # Формируем ответ
        sort_type_display = "реакциям" if sort_by == 'reactions' else "просмотрам"
        result_text = f"🔥 <b>Топ {len(top_posts)} постов из группы '{group_entity.title}' по {sort_type_display}</b>\n"
        result_text += f"📊 <i>Анализ проведен по всей истории канала</i>\n\n"
        
        for i, post in enumerate(top_posts, 1):
            result_text += f"<b>{i}.</b> <a href='{post['link']}'>Пост #{post['message_id']}</a>\n"
            
            if sort_by == 'views':
                result_text += f"👁️ <b>{post['views']}</b> просмотров\n"
                if post['reactions_count'] > 0:
                    reactions_info = f" ({post['reactions']})" if post['reactions'] else ""
                    result_text += f"❤️ {post['reactions_count']} реакций{reactions_info}\n"
            else:
                reactions_info = f" ({post['reactions']})" if post['reactions'] else ""
                result_text += f"❤️ <b>{post['reactions_count']}</b> реакций{reactions_info}\n"
                if post['views'] > 0:
                    result_text += f"👁️ {post['views']} просмотров\n"
            
            # Обрезаем текст поста если он слишком длинный
            post_text = post['text'][:100] + "..." if len(post['text']) > 100 else post['text']
            result_text += f"📝 {post_text}\n\n"
        
        # Разбиваем сообщение если оно слишком длинное
        if len(result_text) > 4000:
            # Отправляем первую часть
            await processing_msg.edit_text(result_text[:4000], parse_mode="HTML", disable_web_page_preview=True)
            
            # Отправляем остальные части
            remaining_text = result_text[4000:]
            while remaining_text:
                chunk = remaining_text[:4000]
                remaining_text = remaining_text[4000:]
                await message.answer(chunk, parse_mode="HTML", disable_web_page_preview=True)
        else:
            await processing_msg.edit_text(result_text, parse_mode="HTML", disable_web_page_preview=True)
            
    except Exception as e:
        logger.error(f"Ошибка при обработке сообщения: {e}")
        await message.answer("❌ Произошла ошибка при анализе группы. Попробуйте позже")

async def main():
    """Основная функция запуска бота"""
    try:
        # Проверяем существование файла сессии
        session_file = session_path + '.session'
        if os.path.exists(session_file):
            logger.info("📁 Найден файл сессии, пытаюсь восстановить авторизацию...")
        else:
            logger.info("📁 Файл сессии не найден, потребуется авторизация...")
        
        # Запускаем Telegram клиент с сохранением сессии
        await client.start()
        logger.info("Telegram клиент запущен")
        
        # Проверяем, что клиент авторизован как пользователь
        if not await client.is_user_authorized():
            logger.error("❌ Клиент не авторизован как пользователь. Нужна авторизация.")
            logger.info("📱 Пожалуйста, введите номер телефона и код подтверждения...")
            return
        
        logger.info("✅ Клиент авторизован как пользователь")
        
        # Запускаем бота
        logger.info("🚀 Запуск бота...")
        await dp.start_polling(bot)
        
    except Exception as e:
        logger.error(f"Ошибка при запуске бота: {e}")
    finally:
        # Не отключаем клиент, чтобы сохранить сессию
        logger.info("Остановка бота...")

if __name__ == "__main__":
    asyncio.run(main())
