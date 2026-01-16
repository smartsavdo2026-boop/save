"""
Telegram Saver Bot - Main functionality
"""
import requests
import json
import re
import os
import time
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from config import BOT_TOKEN, COBALT_API, TEMP_DIR, MAX_FILE_SIZE, USER_AGENT
import threading
from datetime import datetime

# Dictionary to store user download history
user_history = {}

def get_file_size_mb(size_bytes):
    """Convert bytes to MB"""
    return round(size_bytes / 1024 / 1024, 2)

def send_message(chat_id, text, options=None):
    """Send text message to Telegram chat"""
    if options is None:
        options = {}
    
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    data = {
        'chat_id': chat_id,
        'text': text,
        'parse_mode': 'HTML',
        **options
    }
    
    try:
        response = requests.post(url, data=data, timeout=10)
        return response.json()
    except Exception as e:
        print(f"[ERROR] Send message: {e}")
        return {'ok': False}


def send_media(chat_id, file_path, caption=""):
    """Send video/file to Telegram chat"""
    if not os.path.exists(file_path):
        print(f"[ERROR] File not found: {file_path}")
        return {'ok': False}
    
    # Determine media type based on extension
    extension = Path(file_path).suffix.lower()
    video_extensions = ['.mp4', '.m4v', '.mov', '.avi']
    
    if extension in video_extensions:
        method = "sendVideo"
        field_name = 'video'
    else:
        method = "sendDocument"
        field_name = 'document'
    
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
    
    try:
        with open(file_path, 'rb') as f:
            files = {
                field_name: f,
            }
            data = {
                'chat_id': chat_id,
                'caption': caption,
                'parse_mode': 'HTML'
            }
            response = requests.post(url, files=files, data=data, timeout=600)
        return response.json()
    except Exception as e:
        print(f"[ERROR] Send media: {e}")
        return {'ok': False}


def delete_message(chat_id, message_id):
    """Delete a message from Telegram chat"""
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/deleteMessage"
    data = {
        'chat_id': chat_id,
        'message_id': message_id
    }
    
    try:
        requests.post(url, data=data, timeout=10)
    except Exception as e:
        print(f"[ERROR] Delete message: {e}")


def handle_update(update):
    """Handle incoming Telegram update"""
    if 'message' not in update:
        return
    
    message = update['message']
    chat_id = message['chat']['id']
    text = message.get('text', '')
    
    # Handle commands
    if text == '/start':
        send_message(
            chat_id,
            "<b>Salom! Men Saver Botman.</b>\n\n"
            "Men orqali Instagram, TikTok, YouTube va boshqa platformalardan video yuklab olishingiz mumkin.\n\n"
            "Shunchaki havola yuboring!"
        )
        return
    elif text == '/help':
        handle_help_command(chat_id)
        return
    elif text == '/stats':
        handle_stats_command(chat_id)
        return
    elif text == '/clear':
        handle_clear_command(chat_id)
        return
    
    # Check for URL in message
    url_pattern = r'https?://[^\s]+'
    match = re.search(url_pattern, text)
    
    if match:
        url = match.group(0)
        print(f"[INFO] Processing URL: {url}")
        
        # Send "processing" message
        status_msg = send_message(chat_id, "⌛ <i>So'rov yuborilmoqda...</i>")
        status_id = None
        if status_msg.get('ok'):
            status_id = status_msg.get('result', {}).get('message_id')
        
        # Call Cobalt API
        try:
            api_response = requests.post(
                COBALT_API,
                json={
                    'url': url,
                    'videoCodec': 'h264',
                    'videoQuality': '720',
                    'isAudioOnly': False,
                    'isNoTTWatermark': True
                },
                headers={
                    'Accept': 'application/json',
                    'Content-Type': 'application/json'
                },
                timeout=30
            )
            data = api_response.json()
        except Exception as e:
            send_message(chat_id, f"❌ <b>API Xatoligi:</b> {e}")
            update_user_stats(chat_id, False)
            if status_id:
                delete_message(chat_id, status_id)
            return
        
        # Process API response
        if 'url' in data:
            download_url = data['url']
            
            # Generate filename
            parsed_url = urlparse(download_url)
            base_filename = os.path.basename(parsed_url.path)
            filename = f"{int(time.time())}_{re.sub(r'[^a-zA-Z0-9._-]', '_', base_filename)}"
            if not Path(filename).suffix:
                filename += '.mp4'
            
            local_path = os.path.join(TEMP_DIR, filename)
            
            print(f"[INFO] Downloading to: {local_path}")
            send_message(chat_id, "📥 <i>Fayl serverga yuklanmoqda...</i>")
            
            # Download file
            try:
                response = requests.get(
                    download_url,
                    headers={'User-Agent': USER_AGENT},
                    timeout=600,
                    stream=True
                )
                response.raise_for_status()
                
                with open(local_path, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=8192):
                        if chunk:
                            f.write(chunk)
                
                # Check file size
                file_size = os.path.getsize(local_path)
                
                if file_size > MAX_FILE_SIZE:
                    send_message(
                        chat_id,
                        f"❌ <b>Fayl juda katta:</b> Limit 500MB. Fayl hajmi: {get_file_size_mb(file_size)} MB"
                    )
                    update_user_stats(chat_id, False)
                    os.remove(local_path)
                elif file_size == 0:
                    send_message(chat_id, "❌ <b>Xatolik:</b> Fayl bo'sh bo'lib qoldi.")
                    update_user_stats(chat_id, False)
                    os.remove(local_path)
                else:
                    print(f"[INFO] File downloaded: {get_file_size_mb(file_size)} MB")
                    send_message(chat_id, "⬆️ <i>Telegramga yuborilmoqda...</i>")
                    
                    # Send file to Telegram
                    send_res = send_media(chat_id, local_path, "✅ Yuklab olindi via @SaverBot")
                    
                    if send_res.get('ok'):
                        update_user_stats(chat_id, True, file_size)
                    else:
                        error = send_res.get('description', 'Noma\'lum xatolik')
                        send_message(chat_id, f"❌ <b>Telegram yuborishda xatolik:</b> {error}")
                        update_user_stats(chat_id, False)
                    
                    # Cleanup
                    try:
                        os.remove(local_path)
                    except:
                        pass
            
            except Exception as e:
                send_message(chat_id, f"❌ <b>Yuklab olishda xatolik:</b> {e}")
                update_user_stats(chat_id, False)
                if os.path.exists(local_path):
                    try:
                        os.remove(local_path)
                    except:
                        pass
        else:
            error_text = data.get('text', 'Havolani qayta ishlashda xatolik yuz berdi.')
            send_message(chat_id, f"❌ <b>Cobalt API:</b> {error_text}")
            update_user_stats(chat_id, False)
        
        # Delete status message
        if status_id:
            delete_message(chat_id, status_id)


def handle_help_command(chat_id):
    """Handle /help command"""
    help_text = """
<b>📱 Saver Bot - Yordam</b>

Botdan foydalanish oson:
1. Istalgan video havola yuboring
2. Bot videoni yuklab beradi
3. Video Telegramda sifatli ravishda yuboriladi

<b>Qo'llab-quvvatlanadigan platformalar:</b>
✅ Instagram (reels, video, carousel)
✅ TikTok
✅ YouTube (shorts, video)
✅ Facebook
✅ Twitter
✅ Snapchat
✅ Reddit
✅ Pinterest
✅ Telegram

<b>Cheklashlar:</b>
📦 Maksimal fayl o'lchami: 500MB
⏱️ Fayl yuklab olish: maksimal 10 minut

<b>Buyruqlar:</b>
/start - Boshlanish
/help - Bu xabar
/stats - Statistika
/clear - Tarixni tozalash

<i>Muammo bo'lsa, havola yuboring!</i>
    """
    send_message(chat_id, help_text)


def handle_stats_command(chat_id):
    """Handle /stats command"""
    if chat_id in user_history:
        history = user_history[chat_id]
        stats_text = f"""
<b>📊 Sizning Statistika</b>

Jami undirganlar: {history.get('total_downloads', 0)}
Muvaffaqiyatli: {history.get('successful', 0)}
Xatoliklar: {history.get('failed', 0)}
Umumiy fayl o'lchami: {get_file_size_mb(history.get('total_size', 0))} MB

So'ngi undirish: {history.get('last_download', 'Hali yo'q')}
        """
    else:
        stats_text = "<b>📊 Sizning Statistika</b>\n\nHali hech narsa yuklab olmadingiz."
    
    send_message(chat_id, stats_text)


def handle_clear_command(chat_id):
    """Handle /clear command"""
    if chat_id in user_history:
        del user_history[chat_id]
    send_message(chat_id, "✅ Tarix tozalandi!")


def update_user_stats(chat_id, success=True, file_size=0):
    """Update user statistics"""
    if chat_id not in user_history:
        user_history[chat_id] = {
            'total_downloads': 0,
            'successful': 0,
            'failed': 0,
            'total_size': 0,
            'last_download': ''
        }
    
    history = user_history[chat_id]
    history['total_downloads'] += 1
    
    if success:
        history['successful'] += 1
        history['total_size'] += file_size
        history['last_download'] = datetime.now().strftime('%Y-%m-%d %H:%M')
    else:
        history['failed'] += 1


def send_inline_keyboard(chat_id, text, buttons):
    """Send message with inline keyboard"""
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    keyboard = {'inline_keyboard': buttons}
    
    data = {
        'chat_id': chat_id,
        'text': text,
        'parse_mode': 'HTML',
        'reply_markup': json.dumps(keyboard)
    }
    
    try:
        response = requests.post(url, data=data, timeout=10)
        return response.json()
    except Exception as e:
        print(f"[ERROR] Send keyboard: {e}")
        return {'ok': False}


def get_video_quality_options(chat_id, url):
    """Get available video quality options"""
    buttons = [
        [{'text': '🎬 1080p (Best)', 'callback_data': f'quality_1080_{url}'}],
        [{'text': '📹 720p (Default)', 'callback_data': f'quality_720_{url}'}],
        [{'text': '📺 480p (Fast)', 'callback_data': f'quality_480_{url}'}],
        [{'text': '🎵 Audio Only', 'callback_data': f'quality_audio_{url}'}]
    ]
    send_inline_keyboard(chat_id, "<b>Video sifatini tanlang:</b>", buttons)
