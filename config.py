import os
from datetime import timedelta


class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'a_very_secret_key_for_canteen_system'  # Flask会话密钥

    # MongoDB 配置
    MONGO_URI = "mongodb://localhost:27017/"  # 您的MongoDB连接字符串
    MONGO_DB_NAME = "canteen_db"  # 数据库名称

    # Redis 配置
    REDIS_HOST = "localhost"
    REDIS_PORT = 6379
    REDIS_DB = 0  # Redis数据库索引
    REDIS_PASSWORD = "123456"

    # 推荐系统配置
    TOP_N_RECOMMENDATIONS = 5  # 推荐菜品数量
    RECOMMENDATION_CACHE_TTL = 3600  # 推荐结果缓存时间（秒）

    # 购物车配置 (新增配置，保持与上一次更新一致)
    CART_TTL = timedelta(days=1).total_seconds()  # 购物车有效期 1 天