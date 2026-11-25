DIS - DETAILED INFORMATION SYSTEM

CONTENTS
- DIS.py: Main application source
- assets/dis_logo.png: Universal DIS corporate logo
- Run_DIS.bat: Windows launcher
- requirements.txt: Python package requirements

HOW TO RUN
1. Install Python 3.10 or newer on Windows.
2. If Pillow is not installed, open Command Prompt in this folder and run:
      py -m pip install -r requirements.txt
3. Double-click Run_DIS.bat.

DATABASE SAFETY
This update intentionally keeps the existing database location:
%LOCALAPPDATA%\AHPartsManager\ah_parts.db
It does not delete or replace your current database. Keep a backup of this file before making major changes.

LOGIN PAGE
The login page now uses the universal DIS identity, with Login, Create New Account,
Remember Me, Show Password, Settings information, and Exit controls visible in the card.
The app's business modules and authentication/database logic are retained.
