# KaamLink

Connecting everyday recruiters on smartphones with local workers who only have basic keypad phones and no internet.

## How It Works
- **Recruiters (Web):** Post short-term local jobs (PKR), review applicants, accept a worker, and rate completed work (1–5).
- **Workers (No Internet / Keypad Phone):** Register and apply via a **USSD Menu Simulator** or through a local **Shopkeeper Registration Form** ("Verified" strictly means registered by a partner shop).
- **Notifications:** Workers receive job confirmations in a **Simulated SMS Inbox**.

> **Transparency Note:** USSD and SMS features in this prototype are **simulated** for demo purposes and do not connect to a live telecom gateway. No CNICs, wallets, or fees are collected.

## Tech Stack
- Python 3, Flask, SQLite, Jinja2, plain CSS, minimal JS
- Single shared SQLite database & single shared matching module (`matching.py`)

## Quick Start
```bash
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
python seed.py
python test_stage1.py

Live URL: https://your-service-name.onrender.com
