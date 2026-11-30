# روی VPS با Ubuntu/Debian
cd /opt
sudo git clone https://github.com/Tttir01/bitpin-ai-telegram-bot.git
cd bitpin-ai-telegram-bot

# virtualenv
sudo python3 -m venv venv
sudo source venv/bin/activate
sudo pip install python-dotenv requests

# ساخت .env
nano .env          # مقادیر واقعی را وارد کن

# تست paper mode
python -m live.run_live