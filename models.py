from pymongo import MongoClient
from bson.objectid import ObjectId
import redis
from datetime import datetime, timedelta
import json
import pandas as pd
# 假设 config.py 包含数据库和缓存配置
from config import Config

# 确保 CustomJsonEncoder 存在 (用于序列化 datetime 和 ObjectId)
try:
    from json_encoder import CustomJsonEncoder
except ImportError:
    class CustomJsonEncoder(json.JSONEncoder):
        def default(self, obj):
            if isinstance(obj, datetime):
                return obj.isoformat()
            if isinstance(obj, ObjectId):
                return str(obj)
            return super().default(obj)
    # print("Warning: CustomJsonEncoder not found. Using simple fallback.")

# MongoDB 连接
client = MongoClient(Config.MONGO_URI)
db = client[Config.MONGO_DB_NAME]

# Redis 连接
redis_client = redis.StrictRedis(host=Config.REDIS_HOST, port=Config.REDIS_PORT, db=Config.REDIS_DB,
                                 password=Config.REDIS_PASSWORD, decode_responses=True)

# 确保 BehaviorLog 上的索引存在
try:
    # 增加 order_id 索引，以支持基于订单项的评分唯一性检查
    db.behavior_logs.create_index([
        ("user_id", 1),
        ("dish_id", 1),
        ("order_id", 1),  # <-- 新增索引字段
        ("action", 1),
        ("timestamp", -1)
    ], name="user_dish_order_action_time_index", background=True)

    # 确保 dishes 集合的 dish_id 字段是唯一索引
    db.dishes.create_index([("dish_id", 1)], unique=True, background=True)
    # print("MongoDB 索引创建/检查成功。")
except Exception as e:
    print(f"MongoDB 索引创建失败: {e}")


class Dish:
    collection = db.dishes

    @staticmethod
    def create(dish_data):
        dish_data['created_at'] = datetime.now()
        # 确保新菜品有销量和评分计数，防止后续 KeyError
        if 'sales_count' not in dish_data:
            dish_data['sales_count'] = 0
        dish_data['rating_count'] = 0
        dish_data['average_rating'] = 0.0
        return Dish.collection.insert_one(dish_data)

    @staticmethod
    def get_all():
        """从数据库获取所有菜品数据。"""
        return list(Dish.collection.find({}))

    @staticmethod
    def get_by_id(dish_id):
        try:
            return Dish.collection.find_one({"_id": ObjectId(dish_id)})
        except:
            return None

    @staticmethod
    def get_by_dish_id(dish_id_str):
        return Dish.collection.find_one({"dish_id": dish_id_str})

    @staticmethod
    def update(dish_id, update_data):
        return Dish.collection.update_one({"_id": ObjectId(dish_id)}, {"$set": update_data})

    @staticmethod
    def delete(dish_id):
        return Dish.collection.delete_one({"_id": ObjectId(dish_id)})

    @staticmethod
    def increment_sales(dish_id_str, quantity=1):
        """增加菜品的销量统计"""
        return Dish.collection.update_one(
            {"dish_id": dish_id_str},
            {"$inc": {"sales_count": quantity}}
        )

    @staticmethod
    def recalculate_rating_from_logs(dish_id_str):
        """
        从 BehaviorLog 中重新计算菜品的平均评分和评分次数。
        """
        # 1. 聚合查询：从 BehaviorLog 中获取最新的评分列表
        # 注意：这里的聚合是针对菜品级别的总分和总次数，与 log_rating 的唯一性策略无关
        pipeline = [
            # 匹配评分行为和目标菜品
            {"$match": {"dish_id": dish_id_str, "action": "rate", "rating": {"$exists": True}}},
            # 计算总和与总数
            {"$group": {
                "_id": "$dish_id",
                "total_rating_sum": {"$sum": "$rating"},
                "rating_count": {"$sum": 1}
            }}
        ]

        result = list(db.behavior_logs.aggregate(pipeline))

        new_avg = 0.0
        new_count = 0

        if result:
            new_count = result[0]['rating_count']
            total_sum = result[0]['total_rating_sum']
            if new_count > 0:
                new_avg = total_sum / new_count

        # 2. 更新 dishes 集合
        return Dish.collection.update_one(
            {"dish_id": dish_id_str},
            {"$set": {
                "average_rating": round(new_avg, 2),  # 保留两位小数
                "rating_count": new_count
            }}
        )

    @staticmethod
    def update_rating(dish_id_str, new_rating):
        """
        【已弃用】此方法已弃用。请改用 BehaviorLog.log_rating，它会调用
        Dish.recalculate_rating_from_logs 来确保评分统计的准确性。
        """
        # 保留原逻辑，但标记为弃用
        return False

    @staticmethod
    def get_top_n_dishes_by_sales(n):
        """从MongoDB获取销量最高的N个菜品，使用加权分数计算。"""
        cache_key = f"hot_dishes_weighted:{n}"
        cached_data = redis_client.get(cache_key)

        # 1. 缓存命中：直接返回
        if cached_data:
            return json.loads(cached_data)

        # --- 【安全初始化（针对旧数据）】---
        Dish.collection.update_many({"sales_count": {"$exists": False}}, {"$set": {"sales_count": 0}})
        Dish.collection.update_many({"rating_count": {"$exists": False}}, {"$set": {"rating_count": 0}})
        Dish.collection.update_many({"average_rating": {"$exists": False}}, {"$set": {"average_rating": 0.0}})
        # -----------------------------------

        # 2. 缓存未命中：执行计算逻辑
        all_dishes = list(Dish.collection.find({}))

        if not all_dishes:
            return []  # 确保返回列表而非 None

        # 转换为 DataFrame 进行加权计算
        df = pd.DataFrame(all_dishes)

        # --- 【核心算法】加权推荐逻辑 ---
        W_SALES = 0.6  # 销量权重
        W_RATING = 0.4  # 评分权重
        MIN_RATING_COUNT = 5  # 最小评分数量，用于平滑处理

        # MEAN_RATING
        MEAN_RATING = df['average_rating'].mean() if not df.empty and df['average_rating'].sum() > 0 else 3.0

        # 1. 计算平滑后的评分 (Simplified Bayesian Average)
        df['smoothed_rating'] = (
                                        (MIN_RATING_COUNT * MEAN_RATING) + (
                                        df['rating_count'] * df['average_rating'])
                                ) / (MIN_RATING_COUNT + df['rating_count'])

        # 2. 归一化销量 (0-1)
        max_sales = df['sales_count'].max()
        df['normalized_sales'] = df['sales_count'] / max_sales if max_sales > 0 else 0

        # 3. 归一化评分 (0-1, 假设满分 5 分)
        df['normalized_rating'] = df['smoothed_rating'] / 5.0

        # 4. 计算最终加权分数
        df['final_score'] = (df['normalized_sales'] * W_SALES) + (df['normalized_rating'] * W_RATING)
        # ---------------------------------

        # 排序并提取前 N 个
        top_dishes_df = df.sort_values(by='final_score', ascending=False).head(n)

        # 转换为列表并格式化
        top_dishes = top_dishes_df.to_dict('records')

        for dish in top_dishes:
            # 确保 ObjectId 转换为字符串
            if '_id' in dish:
                dish['_id'] = str(dish['_id'])
            # 【保留 final_score】以便 Analytics.get_overall_ranking 使用
            if 'name' in dish:
                dish['dish_name'] = dish['name']
                # 可以删除 'name' 字段以保持返回结构整洁
                # del dish['name']
            # 清理 Pandas/Mongo 添加的额外字段
            for field in ['smoothed_rating', 'normalized_sales', 'normalized_rating']:
                if field in dish:
                    del dish[field]

        # 缓存结果
        redis_client.setex(cache_key, Config.RECOMMENDATION_CACHE_TTL,
                           json.dumps(top_dishes, cls=CustomJsonEncoder))

        # 3. 返回计算结果
        return top_dishes


class User:
    collection = db.users

    @staticmethod
    def create(user_data):
        user_data['created_at'] = datetime.now()
        user_data['last_login'] = datetime.now()
        return User.collection.insert_one(user_data)

    @staticmethod
    def get_by_id(user_id):
        return User.collection.find_one({"_id": ObjectId(user_id)})

    @staticmethod
    def get_by_username(username):
        return User.collection.find_one({"username": username})

    @staticmethod
    def get_all_user_ids():
        return [str(u['_id']) for u in User.collection.find({}, {'_id': 1})]

    # Flask-Login 需要的接口
    def __init__(self, user_id):
        self.id = user_id

    @property
    def is_authenticated(self):
        return True

    @property
    def is_active(self):
        return True

    @property
    def is_anonymous(self):
        return False

    def get_id(self):
        return str(self.id)

    @staticmethod
    def get(user_id):
        user_data = User.collection.find_one({"_id": ObjectId(user_id)})
        if user_data:
            return User(user_id)
        return None


class Order:
    collection = db.orders

    @staticmethod
    def create(user_id, items, total_amount):
        """
        创建一个详细订单。
        items 结构: [{'dish_id': str, 'quantity': int, 'price': float (单价), 'subtotal': float}]
        """
        if not isinstance(items, list):
            print(f"Warning: Attempted to create order with non-list items type: {type(items)}")
            items = []

        # 【修改点 1】为订单中的每个菜品行生成一个唯一的 order_line_id (或使用 order._id + dish_id)
        # 为了兼容前端，我们只需要确保 order._id 作为唯一标识符即可，BehaviorLog 会用到它。

        order_data = {
            "user_id": str(user_id),
            "order_details": items,  # 存储在 'order_details'
            "total_amount": total_amount,
            "status": "completed",
            "created_at": datetime.now()
        }
        return Order.collection.insert_one(order_data)

    @staticmethod
    def get_by_user_id(user_id):
        """获取用户的所有详细订单，并按照时间倒序排列"""
        orders = list(Order.collection.find({"user_id": str(user_id)}).sort("created_at", -1))

        for order in orders:
            order['_id'] = str(order['_id'])

            items_list = order.get('order_details')  # 尝试从新的键名获取

            if items_list is None:
                items_list = order.get('items')  # 兼容旧的键名获取

            if not isinstance(items_list, list):
                items_list = []

            for item in items_list:
                if isinstance(item, dict) and 'dish_id' in item:
                    dish = Dish.get_by_dish_id(item['dish_id'])
                    if dish:
                        item['dish_name'] = dish.get('name', "未知菜品")
                        item['dish_image'] = dish.get('image_url', '/static/images/default.jpg')
                    else:
                        item['dish_name'] = "未知菜品"
                        item['dish_image'] = '/static/images/default.jpg'

            order['order_line'] = items_list  # 统一返回给模板的键名

        return orders

    @staticmethod
    def get_all_orders():
        return list(Order.collection.find({}).sort("created_at", -1))


class BehaviorLog:
    collection = db.behavior_logs

    @staticmethod
    def create(log_data):
        log_data['timestamp'] = datetime.now()
        return BehaviorLog.collection.insert_one(log_data)

    @staticmethod
    def log_view(user_id, dish_id_str):
        return BehaviorLog.create({
            "user_id": str(user_id),
            "dish_id": dish_id_str,
            "action": "view"
        })

    @staticmethod
    def log_checkout(user_id, items, total_amount):
        """
        用户结算行为日志：
        1. 创建详细订单
        2. 记录购买行为日志 (每个菜品项一条)
        3. 更新菜品销量
        """
        if not isinstance(items, list):
            print(f"Warning: items passed to log_checkout is not a list: {type(items)}")
            return False

        # 1. 创建订单 (先创建订单，获取其 _id)
        order_result = Order.create(user_id, items, total_amount)
        order_id_str = str(order_result.inserted_id)  # 获取新订单的 ID

        # 2. 记录行为日志 & 3. 更新销量
        if items and isinstance(items, list):
            for item in items:
                dish_id_str = item['dish_id']
                quantity = item['quantity']

                # 记录购买行为日志 (用于推荐系统和分析)
                BehaviorLog.create({
                    "user_id": str(user_id),
                    "dish_id": dish_id_str,
                    "order_id": order_id_str,  # 【新增】记录订单ID
                    "action": "purchase",
                    "quantity": quantity,
                    "price": item['subtotal']
                })

                # 更新菜品销量
                Dish.increment_sales(dish_id_str, quantity)

        return True

    @staticmethod
    def log_rating(user_id, dish_id_str, rating, order_id_str=None):  # 【关键修改 1】接收 order_id_str
        """
        记录用户对菜品的评分 (1-5 星)。
        如果提供了 order_id_str，则根据 (用户, 订单ID, 菜品ID) 确保唯一性。
        如果未提供 order_id_str (例如在 init_data.py 中调用)，则仅根据 (用户, 菜品ID) 确保唯一性，
        并调用 Dish.recalculate_rating_from_logs 来更新菜品统计。
        """
        user_id_str = str(user_id)

        # 1. 构建唯一的过滤条件
        filter_query = {
            "user_id": user_id_str,
            "dish_id": dish_id_str,
            "action": "rate"
        }

        if order_id_str:
            # 【关键修改 2】如果存在订单ID，则根据订单ID来确保唯一性
            filter_query["order_id"] = order_id_str
        # 否则，它仍会匹配用户对该菜品的任何一条评分记录（适用于旧数据或非订单关联的评分）

        # 2. 构建新的评分文档
        new_rating_doc = {
            "user_id": user_id_str,
            "dish_id": dish_id_str,
            "action": "rate",
            "rating": rating,
            "timestamp": datetime.now()
        }

        if order_id_str:
            new_rating_doc["order_id"] = order_id_str  # 【关键修改 3】将订单ID写入日志

        # 3. 使用 replace_one 和 upsert=True 来确保评分的唯一性 (如果存在则替换，不存在则创建)
        result = BehaviorLog.collection.replace_one(
            filter_query,
            new_rating_doc,
            upsert=True
        )

        # 4. 重新计算菜品的平均评分和评分次数
        # 无论插入还是更新，都需要重新计算
        Dish.recalculate_rating_from_logs(dish_id_str)

        return result

    @staticmethod
    def get_user_dish_matrix():
        """生成用户-菜品交互矩阵，用于协同过滤。"""
        pipeline = [
            {"$match": {"action": "purchase"}},
            {"$group": {
                "_id": {"user_id": "$user_id", "dish_id": "$dish_id"},
                "count": {"$sum": "$quantity"}
            }},
            {"$project": {
                "user_id": "$_id.user_id",
                "dish_id": "$_id.dish_id",
                "interaction": "$count",
                "_id": 0
            }}
        ]
        interactions = list(BehaviorLog.collection.aggregate(pipeline))
        return pd.DataFrame(interactions)

    @staticmethod
    def get_user_dish_rating_matrix():
        """
        生成用户-菜品-评分矩阵，用于基于评分的协同过滤。
        """
        pipeline = [
            # 1. 筛选出评分行为
            {"$match": {"action": "rate", "rating": {"$exists": True}}},
            # 2. 避免重复评分导致的错误，需要按 user_id 和 dish_id 分组，取最新的评分
            # 【注意】由于 log_rating 现在只使用 (user_id, dish_id) 或 (user_id, dish_id, order_id) 唯一的记录，
            # 这里可以根据需要调整聚合逻辑。为简化，我们仍然按 (user_id, dish_id) 分组，取平均或最新评分，
            # 确保每个用户对每个菜品在矩阵中只有一条记录。取最新更符合行为习惯。
            {"$sort": {"timestamp": -1}},  # 按时间倒序
            {"$group": {
                "_id": {"user_id": "$user_id", "dish_id": "$dish_id"},
                "rating": {"$first": "$rating"}  # 取最新记录的评分
            }},
            {"$project": {
                "user_id": "$_id.user_id",
                "dish_id": "$_id.dish_id",
                "rating": "$rating",
                "_id": 0
            }}
        ]
        ratings_data = list(BehaviorLog.collection.aggregate(pipeline))
        return pd.DataFrame(ratings_data)


class Cart:
    """
    使用 Redis Hash 存储购物车数据。
    """

    @staticmethod
    def _get_redis_key(user_id):
        return f"cart:{user_id}"

    @staticmethod
    def add_item(user_id, dish_id_str, quantity):
        key = Cart._get_redis_key(user_id)
        current_item = redis_client.hget(key, dish_id_str)

        if current_item:
            # 如果菜品已在购物车，则更新数量
            item_data = json.loads(current_item)
            item_data['quantity'] += quantity
        else:
            # 否则新增
            item_data = {'quantity': quantity}

        redis_client.hset(key, dish_id_str, json.dumps(item_data))
        redis_client.expire(key, int(Config.CART_TTL))
        return item_data['quantity']

    @staticmethod
    def remove_item(user_id, dish_id_str):
        key = Cart._get_redis_key(user_id)
        return redis_client.hdel(key, dish_id_str)

    @staticmethod
    def get_cart_items(user_id):
        key = Cart._get_redis_key(user_id)
        raw_items = redis_client.hgetall(key)

        cart_details = []
        total_price = 0

        for dish_id_str, item_json in raw_items.items():
            item_data = json.loads(item_json)
            dish = Dish.get_by_dish_id(dish_id_str)

            if dish:
                subtotal = item_data['quantity'] * dish['price']
                total_price += subtotal

                cart_details.append({
                    'dish_id': dish_id_str,
                    'dish_name': dish.get('name', "未知菜品"),
                    'dish_price': dish.get('price', 0.0),
                    'quantity': item_data['quantity'],
                    'subtotal': subtotal,
                    'dish_image': dish.get('image_url', '/static/images/default.jpg'),
                    'price': dish.get('price', 0.0)
                })

        return cart_details, total_price

    @staticmethod
    def clear_cart(user_id):
        key = Cart._get_redis_key(user_id)
        return redis_client.delete(key)

    @staticmethod
    def get_cart_count(user_id):
        key = Cart._get_redis_key(user_id)
        return redis_client.hlen(key)


# 数据分析辅助函数
class Analytics:
    """
    数据分析模块：所有方法均使用 MongoDB 聚合管道进行实时计算，并利用 Redis 进行缓存。
    """

    @staticmethod
    def clear_recommendation_cache():
        """清除所有协同过滤推荐缓存"""
        keys = redis_client.keys("user_recommendations:*")
        if keys:
            redis_client.delete(*keys)
            return len(keys)
        return 0

    @staticmethod
    def clear_all_analytics_cache():
        """清除所有用于数据分析图表的 Redis 缓存"""
        analytics_keys = redis_client.keys("analytics:*")
        # 修正通配符，确保匹配 hot_dishes_weighted:*
        hot_dishes_keys = redis_client.keys("hot_dishes*")
        all_keys = analytics_keys + hot_dishes_keys

        if all_keys:
            count = redis_client.delete(*all_keys)
            return count
        return 0

    @staticmethod
    def get_user_consumption_habits():
        """分析用户消费习惯：例如消费次数最多的用户"""
        pipeline = [
            {"$match": {"action": "purchase"}},
            {"$group": {
                "_id": "$user_id",
                "total_purchases": {"$sum": "$quantity"},
                "total_spent": {"$sum": "$price"}
            }},
            {"$sort": {"total_purchases": -1}},
            {"$limit": Config.TOP_N_RECOMMENDATIONS * 2}
        ]
        return list(BehaviorLog.collection.aggregate(pipeline))

    @staticmethod
    def get_dish_popularity_trends():
        """分析菜品热度趋势：例如销量最高的菜品"""
        return Dish.get_top_n_dishes_by_sales(n=Config.TOP_N_RECOMMENDATIONS * 2)

    @staticmethod
    def get_dish_rating_ranking(n=20, min_ratings=5):
        """
        获取菜品的平均评分排名。
        """
        cache_key = f"analytics:rating_ranking:{n}:{min_ratings}"
        cached_data = redis_client.get(cache_key)
        if cached_data:
            # 缓存命中
            return json.loads(cached_data)

        pipeline = [
            # 1. 匹配评分行为
            {"$match": {"action": "rate", "rating": {"$exists": True}}},
            # 2. 按菜品分组，计算平均评分和评分次数
            {"$group": {
                "_id": "$dish_id",
                "average_rating": {"$avg": "$rating"},
                "rating_count": {"$sum": 1}
            }},
            # 3. 过滤掉评分次数不足的菜品 (确保评分具有统计意义)
            {"$match": {"rating_count": {"$gte": min_ratings}}},
            # 4. 连接 Dishes 集合获取菜品名称和分类
            {"$lookup": {
                "from": "dishes",
                "localField": "_id",
                "foreignField": "dish_id",
                "as": "dish_info"
            }},
            {"$unwind": "$dish_info"},
            # 5. 排序：按平均分降序，评分次数降序
            {"$sort": {"average_rating": -1, "rating_count": -1}},
            # 6. 限制数量
            {"$limit": n},
            # 7. 格式化输出
            {"$project": {
                "_id": 0,
                "dish_id": "$_id",
                "dish_name": "$dish_info.name",
                "category": "$dish_info.category",
                "average_rating": {"$round": ["$average_rating", 2]},  # 保留两位小数
                "rating_count": 1
            }}
        ]

        ranking_data = list(BehaviorLog.collection.aggregate(pipeline))

        redis_client.setex(
            cache_key,
            Config.RECOMMENDATION_CACHE_TTL,
            json.dumps(ranking_data, cls=CustomJsonEncoder)
        )
        return ranking_data

    @staticmethod
    def get_overall_ranking(n=20):
        """
        获取基于【销量和评分】加权计算的综合排名。
        """
        # 1. 调用已有的加权方法获取原始数据 (该方法现在保留了 'final_score')
        top_dishes_raw = Dish.get_top_n_dishes_by_sales(n)

        # 2. 格式化数据，使其更适合作为“综合排名”表单
        overall_ranking = []
        for rank, dish in enumerate(top_dishes_raw):
            overall_ranking.append({
                'rank': rank + 1,
                'dish_id': dish.get('dish_id', 'N/A'),
                # 【修复点 1】确保返回菜品名称和分类，以便 analytics.html 渲染表格
                'dish_name': dish.get('name', '未知菜品'),
                'category': dish.get('category', '未知分类'),
                'sales_count': dish.get('sales_count', 0),
                'average_rating': round(dish.get('average_rating', 0.0), 2),
                'rating_count': dish.get('rating_count', 0),
                'overall_score': dish.get('final_score', 0.0)
            })

        return overall_ranking

    @staticmethod
    def get_dish_sales_trend(time_unit="day", days_lookback=30):
        """
        分析在指定时间单位（目前仅支持天）内的总销售额趋势。
        """
        cache_key = f"analytics:trend:{time_unit}:{days_lookback}"
        cached_data = redis_client.get(cache_key)

        if cached_data:
            return json.loads(cached_data)

        start_date = datetime.now() - timedelta(days=days_lookback)

        group_id = {}
        date_sort_keys = {}

        if time_unit == "day":
            group_id = {
                "year": {"$year": "$timestamp"},
                "month": {"$month": "$timestamp"},
                "day": {"$dayOfMonth": "$timestamp"},
            }
            date_sort_keys = {"_id.year": 1, "_id.month": 1, "_id.day": 1}
        else:
            return []

        pipeline = [
            {"$match": {
                "action": "purchase",
                "timestamp": {"$gte": start_date}
            }},
            {"$group": {
                "_id": group_id,
                "total_sales": {"$sum": "$price"}
            }},
            {"$sort": date_sort_keys},
            {"$project": {
                "_id": 0,
                "date_group": "$_id",
                "total_sales": "$total_sales"
            }}
        ]

        trend_data = list(BehaviorLog.collection.aggregate(pipeline))

        final_trends = []
        for item in trend_data:
            group = item.pop('date_group')

            if time_unit == 'day':
                item['date'] = f"{group['year']}-{group['month']:02d}-{group['day']:02d}"

            final_trends.append(item)

        redis_client.setex(
            cache_key,
            Config.RECOMMENDATION_CACHE_TTL,
            json.dumps(final_trends, cls=CustomJsonEncoder)
        )
        return final_trends

    @staticmethod
    def get_hourly_sales_distribution(days_lookback=7):
        """
        分析订单在一天中按小时的分布。
        """
        cache_key = f"analytics:hourly_sales:{days_lookback}"
        cached_data = redis_client.get(cache_key)
        if cached_data:
            return json.loads(cached_data)

        start_date = datetime.now() - timedelta(days=days_lookback)

        pipeline = [
            {"$match": {
                "action": "purchase",
                "timestamp": {"$gte": start_date}
            }},
            {"$group": {
                "_id": {"$hour": "$timestamp"},
                "total_purchases": {"$sum": "$quantity"},
                "total_sales": {"$sum": "$price"}
            }},
            {"$sort": {"_id": 1}},
            {"$project": {
                "_id": 0,
                "hour": "$_id",
                "total_purchases": 1,
                "total_sales": 1
            }}
        ]

        distribution_data = list(BehaviorLog.collection.aggregate(pipeline))

        # 填充缺失的小时 (0-23)
        hourly_map = {item['hour']: item for item in distribution_data}
        full_distribution = []
        for h in range(24):
            full_distribution.append(hourly_map.get(h, {'hour': h, 'total_purchases': 0, 'total_sales': 0.0}))

        redis_client.setex(
            cache_key,
            Config.RECOMMENDATION_CACHE_TTL,
            json.dumps(full_distribution, cls=CustomJsonEncoder)
        )
        return full_distribution

    @staticmethod
    def get_price_range_preference():
        """
        探索用户在不同价格区间的购买偏好。
        """
        cache_key = "analytics:price_range"
        cached_data = redis_client.get(cache_key)
        if cached_data:
            return json.loads(cached_data)

        price_ranges = [0, 10, 20, 30, 40, 999]
        bucket_labels = ["0-10元", "10-20元", "20-30元", "30-40元", "40元以上"]

        pipeline = [
            {"$match": {"action": "purchase"}},

            {"$lookup": {
                "from": "dishes",
                "localField": "dish_id",
                "foreignField": "dish_id",
                "as": "dish_info"
            }},
            {"$unwind": "$dish_info"},

            {"$bucket": {
                "groupBy": "$dish_info.price",
                "boundaries": price_ranges,
                "default": "其它",
                "output": {
                    "total_purchases": {"$sum": "$quantity"},
                    "total_amount": {"$sum": "$price"}
                }
            }},

            {"$project": {
                "_id": 0,
                "price_range": "$_id",
                "total_purchases": 1,
                "total_amount": 1
            }}
        ]

        try:
            results = list(db.behavior_logs.aggregate(pipeline))

            final_data = []
            for item in results:
                label = item['price_range']
                if label in price_ranges:
                    try:
                        index = price_ranges.index(label)
                        label = bucket_labels[index]
                    except ValueError:
                        pass
                item['price_range_label'] = label
                final_data.append(item)

            redis_client.setex(cache_key, Config.RECOMMENDATION_CACHE_TTL,
                               json.dumps(final_data, cls=CustomJsonEncoder))
            return final_data
        except Exception as e:
            return []

    @staticmethod
    def get_dish_category_preference(n=5):
        """
        分析菜品分类的受欢迎程度。
        """
        cache_key = f"analytics:category_preference:{n}"
        cached_data = redis_client.get(cache_key)
        if cached_data:
            return json.loads(cached_data)

        pipeline = [
            {"$match": {"action": "purchase"}},
            {"$lookup": {
                "from": "dishes",
                "localField": "dish_id",
                "foreignField": "dish_id",
                "as": "dish_info"
            }},
            {"$unwind": "$dish_info"},
            {"$group": {
                "_id": "$dish_info.category",
                "total_purchases": {"$sum": "$quantity"},
                "total_sales": {"$sum": "$price"}
            }},
            {"$sort": {"total_purchases": -1}},
            {"$limit": n},
            {"$project": {
                "_id": 0,
                "category": "$_id",
                "total_purchases": 1,
                "total_sales": 1
            }}
        ]

        category_data = list(BehaviorLog.collection.aggregate(pipeline))

        redis_client.setex(
            cache_key,
            Config.RECOMMENDATION_CACHE_TTL,
            json.dumps(category_data, cls=CustomJsonEncoder)
        )
        return category_data

    @staticmethod
    def get_rating_distribution():
        """
        获取用户评分 (1-5星) 的分布情况，用于分析页面的图表。
        """
        cache_key = "analytics:rating_distribution"
        cached_data = redis_client.get(cache_key)
        if cached_data:
            return json.loads(cached_data)

        pipeline = [
            {"$match": {"action": "rate", "rating": {"$in": [1, 2, 3, 4, 5]}}},
            {"$group": {
                "_id": "$rating",  # 按评分值分组
                "count": {"$sum": 1}  # 计数
            }},
            {"$sort": {"_id": 1}},  # 按评分值升序排列
            {"$project": {
                "_id": 0,
                "rating": "$_id",
                "count": "$count"
            }}
        ]

        distribution_data = list(BehaviorLog.collection.aggregate(pipeline))

        # 填充缺失的评分 (1-5星)
        rating_map = {item['rating']: item['count'] for item in distribution_data}
        full_distribution = []
        for r in range(1, 6):
            full_distribution.append({'rating': r, 'count': rating_map.get(r, 0)})

        redis_client.setex(
            cache_key,
            Config.RECOMMENDATION_CACHE_TTL,
            json.dumps(full_distribution, cls=CustomJsonEncoder)
        )
        return full_distribution