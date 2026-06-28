"""
Auto-training loop for clip-bot ML model
Retrains model every 6 hours using latest metrics
"""
import time
import logging
from ml_model import ViralMLModel
from db import init_db

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def train_loop(interval_hours=6):
    """
    Run continuous training loop
    
    Args:
        interval_hours: hours between retraining (default 6)
    """
    init_db()
    model = ViralMLModel()
    
    logger.info(f"Starting auto-training loop (every {interval_hours}h)")
    
    while True:
        try:
            logger.info("Training model from latest metrics...")
            success = model.train(min_samples=10)
            
            if success:
                logger.info("✅ Model training successful")
                
                # Log feature importance
                importance = model.get_feature_importance()
                logger.info(f"Feature importance: {importance}")
            else:
                logger.warning("⚠️ Not enough data for training (need 10+ samples)")
            
        except Exception as e:
            logger.error(f"❌ Training failed: {e}")
        
        # Sleep
        sleep_seconds = interval_hours * 3600
        logger.info(f"Sleeping {interval_hours}h until next training...")
        time.sleep(sleep_seconds)


if __name__ == "__main__":
    train_loop(interval_hours=6)
