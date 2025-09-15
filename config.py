import os
from dotenv import load_dotenv

load_dotenv()

# Telegram Bot Token (получаем от @BotFather)
BOT_TOKEN = os.getenv('BOT_TOKEN')

# Telegram API credentials (получаем на https://my.telegram.org)
API_ID = int(os.getenv('API_ID', 0))
API_HASH = os.getenv('API_HASH')

# Максимальное количество постов для анализа
MAX_POSTS_TO_ANALYZE = int(os.getenv('MAX_POSTS_TO_ANALYZE', 5000))

# Максимальное количество постов для возврата пользователю
MAX_POSTS_TO_RETURN = int(os.getenv('MAX_POSTS_TO_RETURN', 20))