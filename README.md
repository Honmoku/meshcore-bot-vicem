<<<<<<< HEAD
# meshcore-bot-vicem
meshcore-bot extension for AU VicEmergency alerts
=======
# Local plugins and services

Place your own command plugins and service plugins here so they stay separate from bot-provided code.

- **local/commands/** — Python files each defining a command (subclass of `BaseCommand`). Loaded after built-in commands; duplicate names are skipped.
- **local/service_plugins/** — Python files each defining a background service (subclass of `BaseServicePlugin`). Loaded after built-in services; duplicate names are skipped.
- **local/config.ini** — Optional. Merged with main `config.ini`; use it for sections and options for your local plugins and services.

See **docs/local-plugins.md** (or the "Local plugins and services" section in the docs) for how to write a minimal plugin and configure it.


1) Install Upstream Clone of Meshcore-Bot by agessaman

Open your terminal (PowerShell or Command Prompt on Windows) and set up the official upstream repo:

Assuming that meshcore-bot is copied to C:\meshcore-bot, open terminal in the directory c:\

bash

# a) Clone the official upstream repository
git clone https://github.com/agessaman/meshcore-bot
cd meshcore-bot

# b) Copy your backed-up custom files into the local/ directory
# (Ensure local/commands/ and local/service_plugins/ match your plugin layout)

2) Set Up the Python Environment

Download & install Python. In preference, install V3.13 due to 'ephem' issue highlighted in 2b)

https://www.python.org/downloads/

2a) Set Up the Python Environment

Create the virtual environment and install dependencies:

bash
python -m venv .venv

# On Windows:
.venv\Scripts\activate
pip install -r requirements.txt

# On Linux/macOS:
# source .venv/bin/activate
# pip install -r requirements.txt

2b) If 'building wheel for ephem' error occurs

This error happens because pip is trying to compile ephem from C source code without a C compiler, either because requirements.txt pins an older version of ephem or your virtual environment is using a Python version without a matching pre-built binary wheel.

powershell
# Deactivate and remove the current .venv
deactivate
Remove-Item -Recurse -Force .venv

# Create a new .venv with Python 3.13 (or 3.14)
py -3.13 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt

3) Restore Config & Run

1. Copy your backed-up config.ini and meshcore_bot.db into the new meshcore-bot root directory.
2. Start the bot to verify it loads your local/ VicEmergency plugins:

bash
python meshcore_bot.py

4)Initialize VicEmergency addons to Git Inside local/

Open your terminal, navigate into the local/ folder inside your meshcore-bot directory, and push your files:

# 1. Navigate directly into your local/ plugins directory
cd path/to/meshcore-bot/local

# 2. Initialize an independent Git repo inside local/
git init -b main

# 3. Create a .gitignore inside local/ so Python cache files aren't backed up
echo "__pycache__/" > .gitignore
echo "*.pyc" >> .gitignore

# 4. Stage, commit, and push your VicEmergency files
git add .
git commit -m "Initial backup of local VicEmergency plugins"
git remote add origin https://github.com/Honmoku/meshcore-bot-vicem
git push -u origin main

5)Optional: Auto start after Windows poweron or restart

Use Windws Task Manager
Trigger: At system startup
Action: Start a program
Program script: C:\meshcore-bot\.venv\Scripts\pythonw.exe meshcore_bot.py
Start in: C:\meshcore-bot

6) Web Viewer

Live Meshcore-Bot function & status can be seen by opening a webbrowser (such as Chrome) & visiting http://127.0.0.1:8080/

-----------------------------------------------------

7) Updating Upstream meshcore-bot code in the future

Whenever agessaman/meshcore-bot releases new features or bug fixes, update your local installation with:

bash
git pull origin main
pip install -r requirements.txt

(Your local/ plugins, config.ini, and database will remain untouched. Because agessaman/meshcore-bot ignores the local/ directory in its .gitignore, turning local/ into its own independent Git repository lets you version-control and back up your VicEmergency code cleanly without interfering with git pull on the main bot.)

6) Daily Workflow Going Forward

There are two completely isolated Git repositories living cleanly side-by-side:
• To update the mainstream meshcore-bot : Run git pull from the root meshcore-bot/ folder.
• To update the vicem extension : Run git pull from the meshcore-bot/local folder.

6a) Note for the Vicem developer Honmoku)
• To back up the  VicEmergency changes: Run git add ., git commit -m "...", and git push from inside meshcore-bot/local/.
>>>>>>> 0060a86 (Initial backup of local VicEmergency plugins)
