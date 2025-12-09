from datetime import datetime
import pandas as pd
from bson import ObjectId
from sklearn.metrics.pairwise import cosine_similarity
# 假设 models, config, json_encoder 文件已定义
from models import Dish, BehaviorLog, redis_client
from config import Config
import json

# 确保 CustomJsonEncoder 存在
try:
    from json_encoder import CustomJsonEncoder
except ImportError:
    # 临时的 CustomJsonEncoder 定义，用于处理 datetime 和 ObjectId
    class CustomJsonEncoder(json.JSONEncoder):
        def default(self, obj):
            if isinstance(obj, datetime):
                return obj.isoformat()
            if isinstance(obj, ObjectId):
                return str(obj)
            return super().default(obj)

# 假设 Config 中定义了相关参数
MAX_SIMILAR_USERS = getattr(Config, 'MAX_SIMILAR_USERS_TO_CONSIDER', 50)
RECOMMENDATION_CACHE_TTL = getattr(Config, 'RECOMMENDATION_CACHE_TTL', 3600)


class RecommendationEngine:
    """
    基于用户-用户协同过滤的推荐引擎。
    包含热门菜品推荐作为冷启动/降级策略。
    """

    @staticmethod
    def get_hot_dishes(n=Config.TOP_N_RECOMMENDATIONS):
        """
        基于销量的热门菜品推荐。
        直接调用Dish模型中的方法，该方法已集成Redis缓存。
        """
        return Dish.get_top_n_dishes_by_sales(n)

    @staticmethod
    def _get_user_similarity(user_dish_matrix):
        """计算用户之间的相似度 (余弦相似度)"""
        # 如果矩阵为空或只有一个用户，则无法计算相似度
        if user_dish_matrix.empty or user_dish_matrix.shape[0] < 2:
            return pd.DataFrame()

        # 计算用户之间的余弦相似度
        user_similarity = cosine_similarity(user_dish_matrix)
        user_similarity_df = pd.DataFrame(
            user_similarity,
            index=user_dish_matrix.index,
            columns=user_dish_matrix.index
        )
        return user_similarity_df

    @staticmethod
    def recommend_for_user(user_id, n=Config.TOP_N_RECOMMENDATIONS):
        """
        基于相似用户行为的协同过滤推荐。
        如果当前用户没有行为数据，则退化为推荐热门菜品。
        """
        # 尝试从Redis缓存获取用户个性化推荐
        cache_key = f"user_recommendations:{user_id}"
        cached_data = redis_client.get(cache_key)
        if cached_data:
            # print(f"从Redis获取用户 {user_id} 的个性化推荐: {cache_key}")
            return json.loads(cached_data)

        # print(f"从MongoDB计算用户 {user_id} 的个性化推荐...")

        # 1. 获取用户-菜品交互数据 (Pandas DataFrame)
        ratings_df = BehaviorLog.get_user_dish_rating_matrix()

        if ratings_df.empty:
            # print("没有行为交互数据，推荐热门菜品。")
            return RecommendationEngine.get_hot_dishes(n)

        # 2. 构建用户-菜品交互矩阵 (User-Item Matrix)
        user_dish_matrix = ratings_df.pivot_table(
            index='user_id',
            columns='dish_id',
            values='rating'
        ).fillna(0) # 缺失值填充为0 (未评分/交互)

        # 检查当前用户是否存在于交互矩阵中
        if user_id not in user_dish_matrix.index:
            # print(f"用户 {user_id} 没有足够的行为数据，推荐热门菜品。")
            return RecommendationEngine.get_hot_dishes(n)

        # 3. 计算用户相似度
        user_similarity_df = RecommendationEngine._get_user_similarity(user_dish_matrix)

        if user_similarity_df.empty:
            # print("无法计算用户相似度，推荐热门菜品。")
            return RecommendationEngine.get_hot_dishes(n)

        # 4. 找到与当前用户最相似的其他用户
        similar_users = user_similarity_df[user_id].sort_values(ascending=False)
        similar_users = similar_users.drop(user_id) # 排除自己

        if similar_users.empty or similar_users.max() <= 0:
            # print(f"没有找到与用户 {user_id} 相似的其他用户或相似度均不大于0，推荐热门菜品。")
            return RecommendationEngine.get_hot_dishes(n)

        # ----------------------------------------------------------------------
        # 5. 生成推荐列表 (基于评分预测)
        # 修正：将推荐计算逻辑移出 `if similar_users.empty:` 块

        # 获取用户已评分的菜品ID集合 (评分 > 0)
        user_rated_dishes = set(user_dish_matrix.loc[user_id][user_dish_matrix.loc[user_id] > 0].index)

        recommended_dishes = {}
        # 仅考虑相似度大于0的用户，并限制最大数量以提高计算效率
        similar_users_to_check = similar_users[similar_users > 0].head(MAX_SIMILAR_USERS)

        for other_user_id, similarity_score in similar_users_to_check.items():

            # 获取其他用户已评分的菜品ID及其评分 (只看已评分 > 0)
            other_user_ratings = user_dish_matrix.loc[other_user_id]
            rated_by_other_user = other_user_ratings[other_user_ratings > 0]

            for dish_id_str, rating_value in rated_by_other_user.items():
                # 排除当前用户已评分的菜品
                if dish_id_str not in user_rated_dishes:
                    # 预测评分 = 其他用户的评分 * 相似度
                    # 协同过滤核心计算：累加相似用户对未评分菜品的评分权重
                    score = rating_value * similarity_score
                    recommended_dishes[dish_id_str] = recommended_dishes.get(dish_id_str, 0) + score

        # 6. 处理推荐结果
        recommended_dish_details = []
        if recommended_dishes:
            # 按得分降序排序，并获取前N个菜品ID
            sorted_recommendations = sorted(recommended_dishes.items(), key=lambda item: item[1], reverse=True)[:n]

            # 获取推荐菜品的详细信息
            for dish_id_str, score in sorted_recommendations:
                dish = Dish.get_by_dish_id(dish_id_str)
                if dish:
                    # 确保平均评分和评分数存在（从models.py的Dish获取）
                    dish['average_rating'] = dish.get('average_rating', 0.0)
                    dish['rating_count'] = dish.get('rating_count', 0)
                    # 将 ObjectId 转换为字符串以便序列化
                    dish['_id'] = str(dish['_id'])
                    recommended_dish_details.append(dish)

        # 如果个性化推荐结果为空，退化到热门菜品
        if not recommended_dish_details:
            # print(f"未找到个性化推荐结果，退化为热门菜品。")
            recommended_dish_details = RecommendationEngine.get_hot_dishes(n)

        # 存入Redis缓存 (无论结果是否是热门菜品)
        redis_client.setex(cache_key, RECOMMENDATION_CACHE_TTL,
                           json.dumps(recommended_dish_details, cls=CustomJsonEncoder))
        return recommended_dish_details