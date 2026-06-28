YouTube Cookies — Manual Export Prompt
==========================================

Gunakan prompt ini di browser (setelah login YouTube) untuk export cookies manual via DevTools:

---

1. Buka https://www.youtube.com di browser
2. Pastikan sudah login dengan akun Google yang punya channel
3. Tekan F12 (atau Cmd+Option+I di Mac) untuk buka DevTools
4. Pilih tab "Console"
5. Paste kode berikut, tekan Enter:

document.cookie.split(';').map(c => {
    const [name, ...rest] = c.trim().split('=');
    return name + '\t' + rest.join('=');
}).join('\n')

6. Akan muncul output panjang (kumpulan cookie entries)
7. Copy semua output, save ke file: youtube_cookies.txt

FORMAT YANG DIBUTUHKAN yt-dlp:
Tab-separated values dengan header Netscape cookie format:
# Netscape HTTP Cookie File
domain	flag	path	secure	expiration	name	value

---

ALTERNATIF LEBIH MUDAH - Pakai Extension Chrome:
1. Install: https://chromewebstore.google.com/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc
2. Login YouTube dulu
3. Klik extension icon
4. Pilih "youtube.com"
5. Klik "Export" / "Download cookies.txt"
6. File terdownload, upload ke VPS via:
   scp ~/Downloads/cookies.txt ubuntu@VPS_IP:~/clip-bot/credentials/youtube_cookies.txt

---

ALTERNATIF VIA FIREFOX:
1. Install "cookies.txt" extension: https://addons.mozilla.org/en-US/firefox/addon/cookies-txt/
2. Login YouTube
3. Klik extension icon → Export
4. File cookies.txt terdownload

---

VERIFICATION (di VPS):
Setelah upload cookies, test:
yt-dlp --cookies ~/clip-bot/credentials/youtube_cookies.txt -F "https://youtu.be/VIDEO_ID"

Kalau muncul daftar format video = cookies WORKING ✅
