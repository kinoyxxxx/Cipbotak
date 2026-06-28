#!/bin/bash
# Test Script: Generate 1 Video dengan Fix Baru

echo "🧪 TEST: Generate video dengan thumbnail fix"
echo "============================================"
echo ""

cd ~/clip-bot

# Test URL (ganti dengan URL video podcast kamu)
TEST_URL="https://youtube.com/watch?v=PASTE_VIDEO_ID_HERE"

echo "📹 URL: $TEST_URL"
echo ""
echo "⚙️ System akan:"
echo "  1. ✅ Text thumbnail di TOP-LEFT (y=60)"
echo "  2. ✅ Auto-truncate max 30 chars"
echo "  3. ✅ Clip A dan B punya title berbeda"
echo ""
echo "🚀 Starting generation..."
echo ""

# Run bot dengan 1 URL (manual test)
# python3 bot.py

echo ""
echo "📝 CARA MANUAL TEST:"
echo "  1. Jalankan: python3 bot.py"
echo "  2. Paste URL video podcast"
echo "  3. Bot akan generate 2 clips"
echo "  4. Check video output:"
echo "     - Text di TOP-LEFT? ✅"
echo "     - Text max 30 chars? ✅"
echo "     - Clip A ≠ Clip B title? ✅"
echo ""
echo "📂 Output location: ~/clip-bot/output/"
echo ""
echo "🎬 Setelah verify OK, upload ke YouTube"
echo "   dan bandingkan dengan video lama"
