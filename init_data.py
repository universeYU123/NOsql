from models import Dish, User, Order, BehaviorLog, db, redis_client
from datetime import datetime, timedelta
import random


# -------------------------------------------------------------
# 辅助函数：根据 dishes 集合的 sales_count 字段，生成对应的 BehaviorLog 记录 (购买)
# -------------------------------------------------------------
def create_initial_sales_logs(all_dishes_data, user_ids):
    """
    根据菜品初始化时设定的 sales_count，为每个菜品生成伪造的购买日志。
    这些日志将作为数据分析和推荐系统的基础。
    """
    print("开始生成初始 BehaviorLog 购买记录...")

    # 获取所有用户的ID，用于随机分配购买记录
    if not user_ids:
        print("警告: 没有用户ID，跳过生成初始购买日志。")
        return 0

    # 至少需要一些用户来分散购买记录
    min_users = 10
    if len(user_ids) < min_users:
        all_buyers = (user_ids * (min_users // len(user_ids) + 1))[:min_users]
    else:
        all_buyers = user_ids

    total_logs = 0
    start_date = datetime.now() - timedelta(days=90)  # 记录在过去90天内

    logs_to_insert = []

    for dish in all_dishes_data:
        dish_id = dish['dish_id']
        target_sales = dish.get('sales_count', 0)

        if target_sales > 0:
            remaining_sales = target_sales

            while remaining_sales > 0:
                # 随机决定本次购买的数量 (1到3)
                quantity = random.randint(1, min(3, remaining_sales))

                # 随机选择购买用户和时间
                buyer_id = random.choice(all_buyers)
                purchase_time = start_date + timedelta(days=random.randint(0, 89),
                                                       hours=random.randint(0, 23),
                                                       minutes=random.randint(0, 59))

                # 收集购买行为日志
                logs_to_insert.append({
                    "user_id": buyer_id,
                    "dish_id": dish_id,
                    "action": "purchase",
                    "quantity": quantity,
                    # 使用 dish 集合中的 price 字段来计算 subtotal
                    "price": dish.get('price', 1.0) * quantity,
                    "timestamp": purchase_time
                })

                remaining_sales -= quantity
                total_logs += 1

    if logs_to_insert:
        BehaviorLog.collection.insert_many(logs_to_insert)

    print(f"已生成 {total_logs} 条初始 BehaviorLog 记录，用于填充销量图表。")
    return total_logs


# -------------------------------------------------------------
# 【新增】辅助函数：根据用户喜好和菜品标签，生成模拟的评分 BehaviorLog 记录
# -------------------------------------------------------------
def create_initial_ratings_logs(all_dishes_data, all_users_docs):
    """
    模拟生成 BehaviorLog 评分记录 (action: 'rate')。
    评分规则：用户喜好标签（preferences）与菜品标签（tags）匹配度越高，评分越高。
    评分范围: 1 到 5 分 (整数)
    """
    print("开始生成初始 BehaviorLog 评分记录...")

    if not all_users_docs or not all_dishes_data:
        print("警告: 缺少用户或菜品数据，跳过生成初始评分日志。")
        return 0

    # 转换为 ID-Data 映射以便查找
    user_map = {str(u['_id']): u for u in all_users_docs}
    dish_map = {d['dish_id']: d for d in all_dishes_data}

    logs_to_insert = []
    total_ratings = 0

    # 记录在过去60天内
    start_date = datetime.now() - timedelta(days=60)

    # ------------------ 【修改点 1：增加评分密度】 ------------------
    # 模拟每个用户对约 70% 的菜品进行评分
    target_rating_count_per_user = int(len(all_dishes_data) * 0.7)

    # 【修改点 2：模拟更多用户】
    # 鉴于只有 5 个真实用户，这里扩展用户列表，模拟更多用户ID来分散评分记录，确保唯一性。
    # 这样做可以确保每个菜品能获得超过 5 个独立的评分记录。
    simulated_user_ids = list(user_map.keys()) * 5  # 扩展 5 倍用户 ID
    random.shuffle(simulated_user_ids)

    # ------------------------------------------------------------------

    # 使用所有菜品ID列表
    all_dish_ids = list(dish_map.keys())

    # 遍历模拟的用户ID
    for i, user_id in enumerate(simulated_user_ids):
        # 实际的用户数据以真实用户为准，确保喜好标签正确
        real_user_id = user_id
        if i >= len(user_map):
            # 模拟用户行为，这里简单使用第一个用户的偏好
            user_data = list(user_map.values())[0]
        else:
            user_data = user_map.get(user_id)

        user_preferences = set(user_data.get('preferences', []))

        # 随机选择该用户要评分的菜品，数量按比例计算
        # 注意：对于模拟出的重复用户ID，我们需要确保他们评分的是不同的菜品或订单

        # 简单方法：随机抽取菜品列表
        dishes_to_rate = random.sample(all_dish_ids, min(target_rating_count_per_user, len(all_dish_ids)))

        for dish_id in dishes_to_rate:
            dish = dish_map.get(dish_id)
            if not dish:
                continue

            # 将 tags 和 preference (口味) 都视为菜品的特征
            dish_tags = set(dish.get('tags', []) + [dish.get('category'), dish.get('preference')])

            # 计算匹配度：用户喜好标签与菜品标签的交集大小
            match_score = len(user_preferences.intersection(dish_tags))

            # 基础分：从 3.0 开始
            base_rating = 3.0

            # 根据匹配度调整评分：每多一个匹配标签，分数增加 0.4 到 0.8
            rating_adjustment = match_score * random.uniform(0.4, 0.8)

            # 最终模拟评分（限制在 1.0 到 5.0 之间）
            simulated_rating = max(1.0, min(5.0, base_rating + rating_adjustment))

            # 将评分四舍五入到最近的整数 (1到5)
            final_rating = int(round(simulated_rating))

            # 随机化评分时间
            rating_time = start_date + timedelta(days=random.randint(0, 59),
                                                 hours=random.randint(0, 23),
                                                 minutes=random.randint(0, 59))

            # 【重要】使用 i 作为伪造的 order_id 的一部分，以确保每条评分记录在 BehaviorLog.log_rating
            # 内部如果被调用替换时，不会与真实的订单评分冲突。
            # 但由于这里是直接 insert_many，我们不需要 order_id 来保证唯一性，但为了兼容性可以加入。
            # 这里保持不加 order_id，让 models.py 中的 BehaviorLog.log_rating 知道这是初始化评分。

            logs_to_insert.append({
                # 即使是模拟用户，也使用真实的 user_id，因为 models.py 的聚合是基于 user_id 和 dish_id
                "user_id": user_id,
                "dish_id": dish_id,
                "action": "rate",
                "rating": final_rating,  # 新增评分字段
                "timestamp": rating_time,
            })
            total_ratings += 1

    if logs_to_insert:
        # 在插入前对日志进行处理，确保对于同一个 user_id 和 dish_id，只保留最新的评分，
        # 避免在 models.py 的聚合中出现意外。
        # 但由于您的 models.py 中聚合逻辑是求和和求平均，插入所有记录是合理的。
        BehaviorLog.collection.insert_many(logs_to_insert)

    print(f"已生成 {total_ratings} 条初始 BehaviorLog 评分记录。")
    return total_ratings


# -------------------------------------------------------------


def initialize_database():
    print("正在初始化数据库...")

    # --- 强制清理 Redis 和 MongoDB 数据 ---
    try:
        redis_client.flushdb()
        print("已清空 Redis 缓存数据库。")
    except Exception as e:
        print(f"警告：清空 Redis 失败，可能未运行或配置错误。{e}")

    # 清空现有 MongoDB 数据
    db.dishes.drop()
    db.users.drop()
    db.orders.drop()
    db.behavior_logs.drop()
    print(f"已清空 'canteen_db' 数据库中的 dishes, users, orders, behavior_logs 集合。")
    # ----------------------------------------

    # 1. 插入初始菜品数据
    initial_dishes_data = [
        # 主食类 (Staples)
        {
            "dish_id": "D001", "name": "红烧牛肉面", "category": "主食", "price": 18.0,
            "calories": 550, "tags": ["面食", "招牌", "肉类"], "sales_count": 80,
            "image_url": "/static/dish_images/D001.jpg", "ingredients": ["牛肉", "面条", "蔬菜"],
            "preference": "重口味"
        },
        {
            "dish_id": "D002", "name": "香菇滑鸡套餐", "category": "套餐", "price": 22.0,
            "calories": 650, "tags": ["米饭", "均衡", "鸡肉"], "sales_count": 95,
            "image_url": "/static/dish_images/D002.jpg", "ingredients": ["鸡肉", "香菇", "米饭"],
            "preference": "中性"
        },
        {
            "dish_id": "D003", "name": "清炒时蔬盖饭", "category": "套餐", "price": 15.0,
            "calories": 400, "tags": ["素食", "健康", "低卡"], "sales_count": 120,
            "image_url": "/static/dish_images/D003.jpg", "ingredients": ["时令蔬菜", "米饭"],
            "preference": "清淡"
        },
        # 荤菜类 (Meat Dishes)
        {
            "dish_id": "D004", "name": "经典红烧肉", "category": "荤菜", "price": 16.0,
            "calories": 450, "tags": ["招牌", "猪肉", "浓郁"], "sales_count": 75,
            "image_url": "/static/dish_images/D004.jpg", "ingredients": ["五花肉", "酱油", "糖"],
            "preference": "重口味"
        },
        {
            "dish_id": "D005", "name": "麻辣水煮鱼", "category": "荤菜", "price": 25.0,
            "calories": 600, "tags": ["鱼", "麻辣", "大份"], "sales_count": 50,
            "image_url": "/static/dish_images/D005.jpg", "ingredients": ["草鱼", "辣椒", "豆芽"],
            "preference": "辣"
        },
        # 素菜/蛋类 (Vegetables/Eggs)
        {
            "dish_id": "D006", "name": "西红柿炒鸡蛋", "category": "素菜", "price": 10.0,
            "calories": 250, "tags": ["经典", "家常", "清淡"], "sales_count": 150,
            "image_url": "/static/dish_images/D006.jpg", "ingredients": ["西红柿", "鸡蛋"],
            "preference": "清淡"
        },
        {
            "dish_id": "D007", "name": "干锅花菜", "category": "素菜", "price": 13.0,
            "calories": 300, "tags": ["香辣", "素食", "推荐"], "sales_count": 65,
            "image_url": "/static/dish_images/D007.jpg", "ingredients": ["花菜", "辣椒"],
            "preference": "辣"
        },
        # 小吃/汤品 (Snacks/Soup)
        {
            "dish_id": "D008", "name": "紫菜蛋花汤", "category": "汤品", "price": 5.0,
            "calories": 100, "tags": ["清淡", "汤", "低卡"], "sales_count": 180,
            "image_url": "/static/dish_images/D008.jpg", "ingredients": ["紫菜", "鸡蛋"],
            "preference": "清淡"
        },
        {
            "dish_id": "D009", "name": "炸鸡", "category": "小吃", "price": 10.0,
            "calories": 400, "tags": ["油炸", "高热量", "儿童"], "sales_count": 110,
            "image_url": "/static/dish_images/D009.jpg", "ingredients": ["鸡块", "面粉"],
            "preference": "重口味"
        },
        # --- 新增菜品 (D010 - D016) ---
        {
            "dish_id": "D010", "name": "鱼香肉丝", "category": "荤菜", "price": 14.0,
            "calories": 380, "tags": ["川菜", "酸甜", "猪肉"], "sales_count": 145,
            "image_url": "/static/dish_images/D010.jpg", "ingredients": ["猪肉丝", "木耳", "笋"],
            "preference": "中性"
        },
        {
            "dish_id": "D011", "name": "酸辣土豆丝", "category": "素菜", "price": 8.0,
            "calories": 180, "tags": ["经典", "素食", "开胃"], "sales_count": 160,
            "image_url": "/static/dish_images/D011.jpg", "ingredients": ["土豆", "醋", "辣椒"],
            "preference": "辣"
        },
        {
            "dish_id": "D012", "name": "海鲜炒饭", "category": "主食", "price": 20.0,
            "calories": 700, "tags": ["米饭", "海鲜", "高热量"], "sales_count": 70,
            "image_url": "/static/dish_images/D012.jpg", "ingredients": ["虾仁", "米饭", "鸡蛋"],
            "preference": "重口味"
        },
        {
            "dish_id": "D013", "name": "清蒸鲈鱼", "category": "荤菜", "price": 30.0,
            "calories": 350, "tags": ["鱼", "清淡", "健康"], "sales_count": 40,
            "image_url": "/static/dish_images/D013.jpg", "ingredients": ["鲈鱼", "姜丝", "葱"],
            "preference": "清淡"
        },
        {
            "dish_id": "D014", "name": "蔬菜沙拉", "category": "轻食", "price": 12.0,
            "calories": 150, "tags": ["低卡", "素食", "健身"], "sales_count": 85,
            "image_url": "/static/dish_images/D014.jpg", "ingredients": ["生菜", "小番茄", "鸡胸肉"],
            "preference": "清淡"
        },
        {
            "dish_id": "D015", "name": "宫保鸡丁", "category": "荤菜", "price": 15.0,
            "calories": 420, "tags": ["川菜", "酸甜", "鸡肉"], "sales_count": 115,
            "image_url": "/static/dish_images/D015.jpg", "ingredients": ["鸡丁", "花生", "辣椒"],
            "preference": "中性"
        },
        {
            "dish_id": "D016", "name": "香辣小龙虾", "category": "荤菜", "price": 35.0,
            "calories": 800, "tags": ["麻辣", "海鲜", "季节限定"], "sales_count": 60,
            "image_url": "/static/dish_images/D016.jpg", "ingredients": ["小龙虾", "辣椒"],
            "preference": "辣"
        },
    ]
    Dish.collection.insert_many(initial_dishes_data)
    print(f"已插入 {len(initial_dishes_data)} 条菜品数据。")
    all_dishes = {d['dish_id']: d for d in initial_dishes_data}

    # 2. 插入初始用户数据
    initial_users_data = [
        {"username": "student_a", "password": "password", "preferences": ["重口味", "肉类", "面食"]},
        {"username": "student_b", "password": "password", "preferences": ["清淡", "素食", "低卡"]},
        {"username": "student_c", "password": "password", "preferences": ["辣", "套餐", "米饭"]},
        {"username": "student_d", "password": "password", "preferences": ["清淡", "汤", "家常"]},
        {"username": "student_e", "password": "password", "preferences": ["辣", "重口味", "油炸"]},
    ]
    user_ids = []
    # 存储 User Document 对象，以便传递给评分生成函数 (需要 _id)
    all_users_docs = []
    for user_data in initial_users_data:
        result = User.create(user_data)
        # 重新查询获取完整的文档，包括 _id 和插入的数据
        inserted_user = db.users.find_one({'_id': result.inserted_id})
        all_users_docs.append(inserted_user)
        user_ids.append(str(result.inserted_id))
    print(f"已插入 {len(initial_users_data)} 条用户数据。")

    # 3. 生成 BehaviorLog 购买记录 (用于填充初始销量)
    create_initial_sales_logs(initial_dishes_data, user_ids)

    # 3.5. 【新增关键步骤】生成 BehaviorLog 评分记录 (用于评分分析和推荐系统)
    create_initial_ratings_logs(initial_dishes_data, all_users_docs)

    # 4. 强制同步 BehaviorLog 到 Dish.sales_count
    print("正在聚合 BehaviorLog 并同步至 Dish 集合的 sales_count...")

    # 聚合 BehaviorLog 中的 purchase 数量
    pipeline = [
        {"$match": {"action": "purchase"}},
        {"$group": {
            "_id": "$dish_id",
            "total_purchases": {"$sum": "$quantity"}
        }}
    ]
    sales_aggregation = list(BehaviorLog.collection.aggregate(pipeline))

    # 更新 Dish 集合
    update_count = 0
    for item in sales_aggregation:
        result = Dish.collection.update_one(  # 接收更新结果
            {"dish_id": item['_id']},
            {"$set": {"sales_count": item['total_purchases']}},
            upsert=False
        )

        if result.matched_count == 1:
            update_count += 1
        else:
            # 调试信息：如果匹配失败，打印出来
            print(f"!!! 警告: 未找到匹配的菜品 {item['_id']}，更新失败。")

    # 替换原来的打印
    print(f"Dish 集合中的 sales_count 已基于 BehaviorLog 重新计算和同步。成功更新 {update_count} 条记录。")

    # 5. 【新增关键步骤】强制同步 BehaviorLog 评分记录到 Dish 集合的平均评分和次数
    print("正在聚合 BehaviorLog 并同步至 Dish 集合的 average_rating 和 rating_count...")

    rating_pipeline = [
        {"$match": {"action": "rate", "rating": {"$exists": True}}},
        {"$group": {
            "_id": "$dish_id",
            "total_rating_sum": {"$sum": "$rating"},
            "rating_count": {"$sum": 1}
        }}
    ]
    rating_aggregation = list(BehaviorLog.collection.aggregate(rating_pipeline))

    rating_update_count = 0
    for item in rating_aggregation:
        dish_id_str = item['_id']
        new_count = item['rating_count']
        new_sum = item['total_rating_sum']
        new_avg = round(new_sum / new_count, 2) if new_count > 0 else 0.0

        result = Dish.collection.update_one(
            {"dish_id": dish_id_str},
            {"$set": {
                "average_rating": new_avg,
                "rating_count": new_count
            }},
            upsert=False
        )
        if result.matched_count == 1:
            rating_update_count += 1

    print(f"Dish 集合中的平均评分已基于 BehaviorLog 重新计算和同步。成功更新 {rating_update_count} 条记录。")
    # -------------------------------------------------------------------

    # 6. 模拟近期用户行为 (购买行为 - log_checkout 会再次更新 sales_count)
    purchase_scenarios = {
        # student_a: 重口味，肉类，面食 -> D001, D004, D009, D012(海鲜炒饭)
        user_ids[0]: [("D001", 2), ("D004", 1), ("D009", 1), ("D003", 1), ("D012", 2)],
        # student_b: 清淡，素食，低卡 -> D006, D008, D003, D014(沙拉), D013(鲈鱼)
        user_ids[1]: [("D006", 3), ("D008", 2), ("D003", 1), ("D014", 1), ("D013", 1)],
        # student_c: 辣，套餐，米饭 -> D002, D007, D005, D016(小龙虾饭), D011(土豆丝)
        user_ids[2]: [("D002", 2), ("D007", 1), ("D005", 1), ("D016", 1), ("D011", 2)],
        # student_d: 清淡，汤，家常 -> D006, D008, D002, D013(鲈鱼)
        user_ids[3]: [("D006", 2), ("D008", 3), ("D002", 1), ("D013", 1)],
        # student_e: 辣，重口味，油炸 -> D005, D009, D004, D015(宫保鸡丁)
        user_ids[4]: [("D005", 2), ("D009", 1), ("D004", 1), ("D015", 2), ("D010", 1)],
    }

    total_orders = 0
    for user_id, items_to_buy in purchase_scenarios.items():
        order_items = []
        total_amount = 0
        for dish_id_str, quantity in items_to_buy:
            dish = all_dishes.get(dish_id_str)
            if dish:
                price = dish['price']
                subtotal = price * quantity
                total_amount += subtotal
                order_items.append({
                    'dish_id': dish_id_str,
                    'quantity': quantity,
                    'price': price,  # 单价
                    'subtotal': subtotal  # 小计
                })

        if order_items:
            # log_checkout 会创建 Order，并同时创建 BehaviorLog (action: purchase)
            # 并在 dishes 集合中递增 sales_count
            BehaviorLog.log_checkout(user_id, order_items, total_amount)
            total_orders += 1

    print(f"已模拟 {total_orders} 个详细订单和相应的近期购买行为数据。")

    # 7. 模拟一些随机浏览行为
    all_dish_ids_str = list(all_dishes.keys())
    for _ in range(50):  # 增加浏览行为次数
        user = random.choice(user_ids)
        dish = random.choice(all_dish_ids_str)
        BehaviorLog.log_view(user, dish)

    # --- 【新增诊断步骤】8. 检查 Dish 集合中的销量数据 ---
    print("\n--- 诊断：检查 Dish 集合中的销量和评分数据 ---")

    # 尝试从 Dish 集合中获取并打印销量和评分最高的前 5 个菜品
    top_dishes_check = list(
        Dish.collection.find({}, {"name": 1, "sales_count": 1, "average_rating": 1, "rating_count": 1}).sort(
            "sales_count", -1).limit(5))

    if top_dishes_check:
        print("MongoDB Dish 集合中销量最高的前 5 个菜品：")
        for d in top_dishes_check:
            sales = d.get('sales_count', 0)
            avg_rating = d.get('average_rating', 0.0)
            rating_count = d.get('rating_count', 0)
            dish_name = d.get('name', '未知菜品')
            print(f"  {dish_name}: 销量={sales}, 评分={avg_rating:.2f} ({rating_count}评)")
            if sales == 0:
                print(f"!!! 警告：菜品 '{dish_name}' 销量为 0，数据同步可能存在问题！！！")
    else:
        print("警告：Dish 集合为空，初始化失败！")

    print("------------------------------------------\n")

    print("数据库初始化完成！")


if __name__ == "__main__":
    initialize_database()