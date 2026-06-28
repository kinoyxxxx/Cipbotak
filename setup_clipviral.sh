#!/bin/bash
# ClipViral Quick Start Script
# Auto-installs dependencies and verifies system

set -e

echo "🚀 ClipViral System - Quick Start"
echo "=================================="
echo ""

# Check Python version
echo "📌 Checking Python version..."
python3 --version

echo ""
echo "📦 Installing ClipViral dependencies..."
pip install scikit-learn numpy joblib fastapi uvicorn pydantic --quiet

echo ""
echo "🔧 Initializing database..."
python3 -c "from db import init_db; init_db(); print('✅ Database initialized')"

echo ""
echo "✅ Testing ClipViral modules..."
python3 -c "
from viral_scorer import ViralScorer
from clip_selector import ClipSelector
from ml_model import ViralMLModel
from title_engine import TitleEngine
print('✅ All modules loaded successfully')
"

echo ""
echo "🎉 ClipViral System Ready!"
echo ""
echo "📚 Next steps:"
echo "   1. Run bot: python3 bot.py"
echo "   2. Start dashboard (optional): python3 api.py"
echo "   3. Start auto-training (optional): python3 train_loop.py"
echo ""
echo "📖 Read CLIPVIRAL_README.md for full documentation"
