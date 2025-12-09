from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, session
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from models import Dish, User, Order, BehaviorLog, Analytics, Cart, db # 假设 models 包含了所有这些类
from recommendation_engine import RecommendationEngine # 假设 RecommendationEngine 已定义
from config import Config # 假设 Config 已定义
from datetime import datetime
from collections import defaultdict
import logging

app = Flask(__name__)
app.config.from_object(Config)

# 配置日志
logging.basicConfig(level=logging.INFO)
app.logger.setLevel(logging.INFO)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'


# --- 自定义 Jinja2 过滤器 ---
def datetimeformat(value, format='%Y-%m-%d %H:%M:%S'):
    """格式化 datetime 对象为可读字符串"""
    if isinstance(value, datetime):
        return value.strftime(format)
    return value


app.jinja_env.filters['datetimeformat'] = datetimeformat


@login_manager.user_loader
def load_user(user_id):
    """Flask-Login 用户加载函数"""
    return User.get(user_id)


# 在所有模板中注入当前用户和购物车数量
@app.context_processor
def inject_user():
    """将当前用户和购物车数量注入到所有模板中"""
    context = dict(current_user=current_user)
    if current_user.is_authenticated:
        # 这里的 cart_count 默认是种类数，但我们在前端使用 API 获取精确的总件数
        context['cart_count'] = Cart.get_cart_count(current_user.get_id())
    else:
        context['cart_count'] = 0
    return context


# --- 认证相关路由 ---
@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user_data = User.get_by_username(username)
        if user_data and user_data.get('password') == password:
            user = User(str(user_data['_id']))
            login_user(user)
            flash('登录成功！', 'success')
            return redirect(url_for('index'))
        else:
            flash('用户名或密码错误。', 'danger')
    return render_template('login.html')


@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('您已退出登录。', 'info')
    return redirect(url_for('index'))


# --- 主页 ---
@app.route('/')
def index():
    hot_dishes = RecommendationEngine.get_hot_dishes(n=Config.TOP_N_RECOMMENDATIONS)
    # 确保 hot_dishes 不是 None
    hot_dishes = hot_dishes if hot_dishes is not None else []
    return render_template('index.html', hot_dishes=hot_dishes)


# --- 菜品列表 ---
@app.route('/dishes')
@login_required
def dishes():
    all_dishes = Dish.get_all()

    dishes_by_category = defaultdict(list)

    for dish in all_dishes:
        # 确保平均分和评分数存在
        dish['average_rating'] = dish.get('average_rating', 0.0)
        dish['rating_count'] = dish.get('rating_count', 0)

        category = dish.get('category', '其他')
        if '_id' in dish:
            dish['_id'] = str(dish['_id'])

        dishes_by_category[category].append(dish)

    # 排序逻辑 (保持不变)
    category_order = ["主食", "套餐", "荤菜", "素菜", "汤品", "小吃", "轻食", "其他"]
    sorted_categories = []
    temp_dict = dict(dishes_by_category)

    for cat in category_order:
        if cat in temp_dict:
            sorted_categories.append((cat, temp_dict[cat]))
            temp_dict.pop(cat)

    remaining_categories = sorted(temp_dict.items())
    sorted_categories.extend(remaining_categories)

    return render_template(
        'dishes.html',
        dishes_by_category=sorted_categories
    )


# --- 菜品详情 ---
@app.route('/dish/<string:dish_id>')
@login_required
def dish_detail(dish_id):
    dish = Dish.get_by_dish_id(dish_id)
    if not dish:
        flash('菜品不存在！', 'danger')
        return redirect(url_for('dishes'))

    dish['average_rating'] = dish.get('average_rating', 0.0)
    dish['rating_count'] = dish.get('rating_count', 0)

    # 记录查看行为
    BehaviorLog.log_view(current_user.get_id(), dish_id)
    return render_template('dish_detail.html', dish=dish)


# --- 加入购物车 ---
@app.route('/add_to_cart/<string:dish_id>', methods=['POST'])
@login_required
def add_to_cart(dish_id):
    dish = Dish.get_by_dish_id(dish_id)
    if not dish:
        return jsonify({'error': '菜品不存在！'}), 404

    try:
        quantity = int(request.form.get('quantity', 1))
        if quantity <= 0:
            return jsonify({'error': '购买数量无效！'}), 400
    except ValueError:
        return jsonify({'error': '购买数量无效！'}), 400

    Cart.add_item(current_user.get_id(), dish_id, quantity)

    return jsonify({'message': f'成功将 {quantity} 份 {dish["name"]} 加入购物车！'}), 200


# --- API 接口：获取购物车最新摘要 ---
@app.route('/api/cart_summary', methods=['GET'])
@login_required
def cart_summary():
    """返回购物车中商品总数和总金额"""
    user_id = current_user.get_id()

    # 获取总金额
    _, total_price = Cart.get_cart_items(user_id)

    # 获取所有商品详情和总件数
    cart_items_details, _ = Cart.get_cart_items(user_id)
    total_count = sum(item['quantity'] for item in cart_items_details)

    return jsonify({
        'total_price': f'{total_price:.2f}',
        'total_count': total_count
    })


# --- 购物车页面 ---
@app.route('/cart')
@login_required
def cart():
    cart_items, total_price = Cart.get_cart_items(current_user.get_id())
    return render_template('cart.html', cart_items=cart_items, total_price=total_price)


@app.route('/cart/remove/<string:dish_id>', methods=['POST'])
@login_required
def remove_from_cart(dish_id):
    Cart.remove_item(current_user.get_id(), dish_id)
    flash('已移除购物车中的菜品。', 'info')
    return redirect(url_for('cart'))


# --- 订单记录 ---
@app.route('/orders')
@login_required
def orders():
    user_orders = Order.get_by_user_id(current_user.get_id())
    return render_template('orders.html', orders=user_orders)


# --- API 接口：处理用户评分提交 (修复：接收 order_id) ---
@app.route('/api/rate_dish', methods=['POST'])
@login_required
def api_rate_dish():
    """
    接收用户对菜品的评分，记录行为日志，并更新菜品评分统计。
    """
    data = request.get_json()
    dish_id = data.get('dish_id')
    order_id = data.get('order_id')  # <--- 关键修改：接收 order_id

    try:
        rating = int(data.get('rating'))
    except (TypeError, ValueError):
        return jsonify({'error': '评分格式无效，必须是整数。'}), 400

    if not dish_id or not order_id or not (1 <= rating <= 5): # <--- 检查 order_id
        return jsonify({'error': '请求参数缺失或评分超出范围 (1-5)。'}), 400

    user_id = current_user.get_id()

    # 记录评分行为并更新菜品平均分 (注意：这里需要假设 models.py 已修改以接收 order_id)
    # 传入 order_id 作为唯一性检查条件，确保对同一订单项只能评分一次
    log_entry = BehaviorLog.log_rating(user_id, dish_id, rating, order_id) # <--- 传递 order_id

    if log_entry:
        # 清除推荐和分析缓存
        Analytics.clear_recommendation_cache()
        Analytics.clear_all_analytics_cache()

        # 评分成功，返回确认信息
        return jsonify({'message': '评分提交成功！', 'dish_id': dish_id, 'rating': rating}), 200
    else:
        # 如果 log_rating 失败 (例如，数据库写入失败，或 models.py 检查到已评分)
        return jsonify({'error': '评分记录失败，请稍后再试。'}), 500

# --- API 接口：检查订单项评分状态 (新增) ---
@app.route('/api/check_rating_status', methods=['POST'])
@login_required
def api_check_rating_status():
    """
    检查用户是否已对某订单项评分。
    用于 orders.html 页面初始化时禁用已评分的表单。
    """
    data = request.get_json()
    order_id = data.get('order_id')
    dish_id = data.get('dish_id')
    user_id_str = current_user.get_id()

    if not order_id or not dish_id:
        return jsonify({'error': '参数缺失'}), 400

    # 查询 BehaviorLog 中是否存在该用户对该订单/菜品的评分记录
    existing_rating = BehaviorLog.collection.find_one({
        "user_id": user_id_str,
        "dish_id": dish_id,
        "order_id": order_id, # 关键：检查 (用户, 订单ID, 菜品ID) 的唯一性
        "action": "rate"
    })

    if existing_rating:
        # 如果已评分，返回评分值
        return jsonify({'rated': True, 'rating': existing_rating['rating']}), 200
    else:
        # 如果未评分
        return jsonify({'rated': False}), 200


# --- 结算功能 ---
@app.route('/checkout', methods=['POST'])
@login_required
def checkout():
    user_id = current_user.get_id()
    cart_items_details, total_price = Cart.get_cart_items(user_id)

    if not cart_items_details:
        flash('购物车为空，无法结算！', 'danger')
        return redirect(url_for('cart'))

    checkout_items = [
        {'dish_id': item['dish_id'],
         'quantity': item['quantity'],
         'price': item['dish_price'],  # 单价
         'subtotal': item['subtotal']}  # 子项总价
        for item in cart_items_details
    ]

    # log_checkout 会负责创建订单、记录行为日志和更新销量
    BehaviorLog.log_checkout(user_id, checkout_items, total_price)
    Cart.clear_cart(user_id)

    # 结算后清除所有缓存
    Analytics.clear_recommendation_cache()
    Analytics.clear_all_analytics_cache()

    flash(f'结算成功！您已成功购买 {len(checkout_items)} 种菜品，总计 ¥{total_price:.2f}。', 'success')
    return redirect(url_for('orders'))


# --- 推荐系统 ---
@app.route('/recommendations')
@login_required
def recommendations():
    user_id = current_user.get_id()

    # 获取个性化推荐
    personalized_recs = RecommendationEngine.recommend_for_user(user_id, n=Config.TOP_N_RECOMMENDATIONS)
    personalized_recs = personalized_recs if personalized_recs is not None else []

    # 获取热门推荐
    hot_recs = RecommendationEngine.get_hot_dishes(n=Config.TOP_N_RECOMMENDATIONS)
    hot_recs = hot_recs if hot_recs is not None else []

    # 防止个性化推荐和热门推荐重复
    personalized_dish_ids = {d.get('dish_id') for d in personalized_recs if d and d.get('dish_id')}
    filtered_hot_recs = [d for d in hot_recs if d.get('dish_id') not in personalized_dish_ids]

    return render_template('recommendations.html',
                           personalized_recs=personalized_recs,
                           hot_recs=filtered_hot_recs)


# --- 数据分析概览 (更新：新增综合排名数据) ---
@app.route('/analytics')
@login_required
def analytics():
    user_consumption_habits = Analytics.get_user_consumption_habits()
    dish_popularity_trends = Analytics.get_dish_popularity_trends()
    top_categories = Analytics.get_dish_category_preference(n=5)
    price_range_preference = Analytics.get_price_range_preference()
    rating_distribution = Analytics.get_rating_distribution()

    # 【新增】获取综合排名数据 (用于页面表格)
    overall_ranking = Analytics.get_overall_ranking(n=20)

    try:
        sales_trends = Analytics.get_dish_sales_trend(time_unit="day", days_lookback=30)
    except Exception as e:
        flash(f"销售趋势数据加载失败: {e}", 'danger')
        sales_trends = []

    return render_template('analytics.html',
                           user_consumption_habits=user_consumption_habits,
                           dish_popularity_trends=dish_popularity_trends,
                           sales_trends=sales_trends,
                           top_categories=top_categories,
                           price_range_preference=price_range_preference,
                           rating_distribution=rating_distribution,
                           overall_ranking=overall_ranking  # 传入模板
                           )


# --- API 接口：获取菜品销售趋势数据 (用于折线图) ---
@app.route('/api/analytics/sales_trend', methods=['GET'])
@login_required
def api_sales_trend():
    """返回过去30天的销售趋势数据（用于折线图）"""
    try:
        sales_trends = Analytics.get_dish_sales_trend(time_unit="day", days_lookback=30)
        labels = [item['date'] for item in sales_trends]
        data = [item['total_sales'] for item in sales_trends]

        return jsonify({'labels': labels, 'data': data})
    except Exception as e:
        app.logger.error(f"Error fetching sales trend data: {e}")
        return jsonify({'labels': [], 'data': []}), 500


# --- API 接口：获取菜品受欢迎度数据 (用于柱状图/饼图) ---
@app.route('/api/analytics/popularity', methods=['GET'])
@login_required
def api_popularity():
    """返回总销量前10的菜品数据（用于柱状图）"""
    try:
        popularity_data = Analytics.get_dish_popularity_trends()

        top_10 = popularity_data[:10]

        labels = [item['name'] for item in top_10]
        data = [item.get('sales_count', 0) for item in top_10]

        return jsonify({'labels': labels, 'data': data})
    except Exception as e:
        app.logger.error(f"Error fetching popularity data: {e}")
        return jsonify({'labels': [], 'data': []}), 500


# --- API 接口：按小时的订单分布 (用于柱状图) ---
@app.route('/api/analytics/hourly_sales', methods=['GET'])
@login_required
def api_hourly_sales():
    """返回数据"""
    try:
        hourly_data = Analytics.get_hourly_sales_distribution(days_lookback=7)

        # Labels 应该是 0 到 23
        labels = [f"{item['hour']:02d}:00" for item in hourly_data]
        # Data 是总购买数量
        data = [item['total_purchases'] for item in hourly_data]

        return jsonify({'labels': labels, 'data': data})
    except Exception as e:
        app.logger.error(f"Error fetching hourly sales data: {e}")
        return jsonify({'labels': [], 'data': []}), 500


# --- API 接口：价格区间偏好 (用于柱状图/饼图) ---
@app.route('/api/analytics/price_range', methods=['GET'])
@login_required
def api_price_range():
    """返回不同价格区间菜品销量数据 (新功能)"""
    try:
        price_range_data = Analytics.get_price_range_preference()

        labels = [item['price_range_label'] for item in price_range_data]
        # 数据使用总购买份数 (total_purchases)
        data = [item['total_purchases'] for item in price_range_data]

        return jsonify({'labels': labels, 'data': data})
    except Exception as e:
        app.logger.error(f"Error fetching price range data: {e}")
        return jsonify({'labels': [], 'data': []}), 500


# --- API 接口：菜品分类偏好 (用于饼图) ---
@app.route('/api/analytics/category_preference', methods=['GET'])
@login_required
def api_category_preference():
    """返回总销量前5的菜品分类数据"""
    try:
        category_data = Analytics.get_dish_category_preference(n=5)

        labels = [item['category'] for item in category_data]
        # 数据使用总销售额 (total_sales) 或总销量 (total_purchases)
        data = [item['total_sales'] for item in category_data]

        return jsonify({'labels': labels, 'data': data})
    except Exception as e:
        app.logger.error(f"Error fetching category preference data: {e}")
        return jsonify({'labels': [], 'data': []}), 500


# # --- API 接口：获取评分分布数据 (已存在) ---
# @app.route('/api/analytics/rating_distribution', methods=['GET'])
# @login_required
# def api_rating_distribution():
#     """返回评分 (1-5星) 的分布数据（用于柱状图/饼图）"""
#     try:
#         distribution_data = Analytics.get_rating_distribution()
#
#         labels = [f"{item['rating']} 星" for item in distribution_data]
#         data = [item['count'] for item in distribution_data]
#
#         return jsonify({'labels': labels, 'data': data})
#     except Exception as e:
#         app.logger.error(f"Error fetching rating distribution data: {e}")
#         return jsonify({'labels': [], 'data': []}), 500


# --- 【新增 API 接口】: 菜品评分排名图表数据 (满足要求 1) ---
@app.route('/api/analytics/rating_ranking', methods=['GET'])
@login_required
def api_rating_ranking():
    """
    返回平均评分最高的菜品数据 (前10)，用于图表展示。
    数据结构中包含用于表格的完整信息。
    """
    try:
        # 获取评分排名数据 (只取前10用于图表展示)
        # min_ratings=2 表示至少有2次评分的菜品才参与排名，避免新菜品高分虚高
        ranking_data = Analytics.get_dish_rating_ranking(n=10, min_ratings=2)

        # 构造图表所需数据：菜品名称作为标签，平均评分作为数据
        labels = [item['dish_name'] for item in ranking_data]
        data = [item['average_rating'] for item in ranking_data]

        # 返回图表数据和完整的排名列表（供前端在图表下方的表格使用）
        return jsonify({'labels': labels, 'data': data, 'ranking_data': ranking_data}), 200
    except Exception as e:
        app.logger.error(f"Error fetching rating ranking data: {e}")
        return jsonify({'labels': [], 'data': [], 'ranking_data': []}), 500


if __name__ == '__main__':
    app.run(debug=True)