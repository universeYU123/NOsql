document.addEventListener('DOMContentLoaded', function() {
    const checkoutBar = document.getElementById('checkout-bar');
    const cartCountNav = document.querySelector('.cart-badge'); // 导航栏小徽章
    const cartCountBar = document.getElementById('cart-count-bar');
    const cartPriceBar = document.getElementById('cart-price-bar');
    const cartLinkNav = document.querySelector('.cart-link'); // 导航栏购物车链接
    const flashesContainer = document.querySelector('.flashes');

    // --- 购物车浮窗初始化和逻辑 ---
    if (checkoutBar && cartLinkNav) {

        /**
         * @description 异步获取购物车摘要数据，并更新导航栏和浮动结算栏
         */
        function updateCartSummary() {
            const url = '/api/cart_summary';

            // 1. 异步获取数据
            fetch(url)
                .then(response => {
                    if (!response.ok) {
                        // 如果未登录或网络错误，抛出异常，在 catch 中处理
                        throw new Error('网络错误或未登录');
                    }
                    return response.json();
                })
                .then(data => {
                    const totalCount = data.total_count || 0;
                    const totalPrice = data.total_price || '0.00';

                    // 2. 更新导航栏购物车徽章
                    if (cartCountNav) {
                        cartCountNav.textContent = totalCount;
                        if (totalCount > 0) {
                            cartCountNav.style.display = 'inline-block';
                        } else {
                            cartCountNav.style.display = 'none';
                        }
                    }

                    // 3. 更新浮动结算栏数据和显示状态
                    if (checkoutBar) {
                        cartCountBar.textContent = totalCount;
                        cartPriceBar.textContent = `¥${totalPrice}`;

                        if (totalCount > 0) {
                            // 动画显示浮动栏
                            if (checkoutBar.classList.contains('hidden')) {
                                 checkoutBar.classList.remove('hidden');
                                 checkoutBar.style.transform = 'translateY(0)';
                                 checkoutBar.style.opacity = '1';
                            }
                        } else {
                            // 动画隐藏浮动栏
                             checkoutBar.style.transform = 'translateY(100%)';
                             checkoutBar.style.opacity = '0';
                             setTimeout(() => {
                                 checkoutBar.classList.add('hidden');
                             }, 300); // 确保动画结束后隐藏
                        }
                    }
                })
                .catch(error => {
                    console.error('获取购物车摘要失败:', error);
                    // 即使失败也要隐藏结算栏
                    if (checkoutBar) {
                        checkoutBar.classList.add('hidden');
                    }
                });
        }

        // 监听所有加入购物车表单的提交事件
        const forms = document.querySelectorAll('form[action*="/add_to_cart/"]');

        forms.forEach(form => {
            form.addEventListener('submit', function(e) {
                e.preventDefault();
                const formData = new FormData(form);

                fetch(form.action, {
                    method: 'POST',
                    body: formData
                })
                .then(async response => {
                    // 关键的响应处理逻辑
                    const contentType = response.headers.get("content-type");
                    let data;
                    if (contentType && contentType.includes("application/json")) {
                        data = await response.json();
                    } else {
                        // 避免无法解析 JSON 导致失败，提供一个默认成功信息
                        data = { message: '操作成功！' };
                    }

                    // 如果响应状态码不是 2xx (response.ok为 false)，则将其视为错误
                    if (!response.ok) {
                        // 抛出包含错误信息的 Error 对象，进入 .catch() 块
                        throw new Error(data.error || '加入购物车操作失败');
                    }
                    // 状态码是 2xx，返回成功数据
                    return data;

                })
                .then(data => {
                    // **成功回调：后端返回 200 OK 且前端解析成功**
                    updateCartSummary();

                    if (flashesContainer) flashesContainer.innerHTML = '';

                    const message = data.message || '已成功加入购物车';
                    const category = 'success'; // 明确设置为 success

                    if (message) {
                        const alertDiv = document.createElement('div');
                        alertDiv.className = `alert alert-${category}`;
                        alertDiv.textContent = message;
                        if (flashesContainer) {
                            flashesContainer.appendChild(alertDiv);
                            setTimeout(() => {
                                alertDiv.remove();
                            }, 3000);
                        }
                    }

                })
                .catch(error => {
                    // **失败回调：网络错误、响应状态码非 2xx 或解析失败**
                    updateCartSummary();
                    console.error('加入购物车失败:', error);

                    if (flashesContainer) {
                        flashesContainer.innerHTML = ''; // 清空原有提示
                        const errorMessage = error.message.includes('加入购物车操作失败') ?
                                             error.message :
                                             `加入购物车失败: ${error.message}`;

                        const alertDiv = document.createElement('div');
                        alertDiv.className = 'alert alert-danger';
                        alertDiv.textContent = errorMessage;
                        flashesContainer.appendChild(alertDiv);
                        setTimeout(() => {
                            alertDiv.remove();
                        }, 3000);
                    }
                });
            });
        });

        // 页面加载时执行一次，确保浮窗正确初始化
        // 【已修复】: 如果当前页面是 /cart 或 /checkout，则不再显示结算浮窗
        if (window.location.pathname !== '/cart' && window.location.pathname !== '/checkout') {
            updateCartSummary();
        } else {
            // 如果在购物车或结算页面，确保浮窗初始状态就是隐藏的
            if (checkoutBar) {
                checkoutBar.classList.add('hidden');
            }
        }
    }
    // --- 购物车浮窗逻辑结束 ---

    // ==========================================================
    // --- 【图表调用逻辑】: 检查当前页面是否为 /analytics ---
    // ==========================================================
    if (window.location.pathname === '/analytics') {
        // 只有在数据分析页面才调用渲染图表的函数
        renderCharts(
            '/api/analytics/sales_trend',
            '/api/analytics/popularity',
            '/api/analytics/hourly_sales',
            '/api/analytics/category_preference',
            // '/api/analytics/rating_distribution'
        );
    }
});

/**
 * @description 数据分析页面专用的图表渲染逻辑 (支持 5 个图表)
 * 依赖于 Chart.js 库
 */
function renderCharts(salesUrl, popularityUrl, hourlyUrl, categoryUrl) {
    // 检查 Chart.js 是否可用
    if (typeof Chart === 'undefined') {
        const chartContainers = document.querySelectorAll('.chart-container');
        chartContainers.forEach(container => {
            container.innerHTML = '<p class="text-secondary">错误：图表库 Chart.js 未加载。</p>';
        });
        console.error("Chart.js 未加载，无法渲染图表。");
        return;
    }

    // 【新增代码】: 生成一个时间戳作为唯一的缓存破坏参数
    const cacheBuster = `?t=${new Date().getTime()}`;

    // --- 渲染销量趋势图 (折线图) ---
    fetch(salesUrl + cacheBuster) // 使用新的 URL
        .then(response => response.json())
        .then(data => {
            const ctxSales = document.getElementById('salesChart');
            if (ctxSales && data.labels.length > 0) {
                new Chart(ctxSales, {
                    type: 'line',
                    data: {
                        labels: data.labels,
                        datasets: [{
                            label: '日总销售额 (¥)',
                            data: data.data,
                            borderColor: '#e67e22',
                            backgroundColor: 'rgba(230, 126, 34, 0.1)',
                            tension: 0.4,
                            fill: true,
                            pointBackgroundColor: '#d35400'
                        }]
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: {
                            legend: { display: true, position: 'top' },
                            title: { display: true, text: '过去30天日总销售额趋势' }
                        },
                        scales: { y: { beginAtZero: true, title: { display: true, text: '销售额 (¥)' } } }
                    }
                });
            } else if (ctxSales) {
                 ctxSales.closest('.chart-container').innerHTML = '<p class="text-secondary">暂无足够的销售趋势数据来生成图表。</p>';
            }
        })
        .catch(error => console.error('获取销量趋势数据失败:', error));


    // --- 渲染菜品受欢迎度图 (条形图) ---
    fetch(popularityUrl + cacheBuster) // 使用新的 URL
        .then(response => response.json())
        .then(data => {
            const ctxPopularity = document.getElementById('popularityChart');
            if (ctxPopularity && data.labels.length > 0) {
                new Chart(ctxPopularity, {
                    type: 'bar',
                    data: {
                        labels: data.labels,
                        datasets: [{
                            label: '总销量 (份)',
                            data: data.data,
                            backgroundColor: '#3498db',
                            borderColor: '#2980b9',
                            borderWidth: 1
                        }]
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        indexAxis: 'y',
                        plugins: {
                            legend: { display: false },
                            title: { display: true, text: '总销量 Top 10 菜品' }
                        },
                        scales: { x: { beginAtZero: true, title: { display: true, text: '销量 (份)' } } }
                    }
                });
            } else if (ctxPopularity) {
                ctxPopularity.closest('.chart-container').innerHTML = '<p class="text-secondary">暂无菜品销量数据来生成图表。</p>';
            }
        })
        .catch(error => console.error('获取菜品受欢迎度数据失败:', error));


    // --- 【新增图表 1: 按小时订单分布】 (柱状图) ---
    fetch(hourlyUrl + cacheBuster) // 使用新的 URL
        .then(response => response.json())
        .then(data => {
            const ctxHourly = document.getElementById('hourlySalesChart');
            if (ctxHourly && data.labels.length > 0 && data.data.some(d => d > 0)) {
                new Chart(ctxHourly, {
                    type: 'bar',
                    data: {
                        labels: data.labels,
                        datasets: [{
                            label: '订单总份数',
                            data: data.data,
                            backgroundColor: '#16a085',
                            borderColor: '#1abc9c',
                            borderWidth: 1
                        }]
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: {
                            legend: { display: false },
                            title: { display: true, text: '近7天订单小时分布' }
                        },
                        scales: {
                            y: { beginAtZero: true, title: { display: true, text: '订单份数' } },
                            x: { title: { display: true, text: '小时' } }
                        }
                    }
                });
            } else if (ctxHourly) {
                ctxHourly.closest('.chart-container').innerHTML = '<p class="text-secondary">暂无足够的订单小时分布数据。</p>';
            }
        })
        .catch(error => console.error('获取小时订单分布数据失败:', error));


    // --- 【新增图表 2: 菜品分类偏好】 (圆环图) ---
    fetch(categoryUrl + cacheBuster) // 使用新的 URL
        .then(response => response.json())
        .then(data => {
            const ctxCategory = document.getElementById('categoryPreferenceChart');
            if (ctxCategory && data.labels.length > 0 && data.data.some(d => d > 0)) {
                new Chart(ctxCategory, {
                    type: 'doughnut',
                    data: {
                        labels: data.labels,
                        datasets: [{
                            label: '总销售额 (¥)',
                            data: data.data,
                            backgroundColor: [
                                '#9b59b6', '#e74c3c', '#f1c40f', '#2ecc71', '#3498db'
                            ],
                            borderColor: '#fff',
                            borderWidth: 1
                        }]
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: {
                            legend: { position: 'top' },
                            title: { display: true, text: '菜品分类销售额偏好 (Top 5)' }
                        }
                    }
                });
            } else if (ctxCategory) {
                ctxCategory.closest('.chart-container').innerHTML = '<p class="text-secondary">暂无足够的分类偏好数据。</p>';
            }
        })
        .catch(error => console.error('获取分类偏好数据失败:', error));


    // --- 【新增图表 3: 价格区间偏好分析】 (极坐标图/Polar Area Chart) ---
    fetch('/api/analytics/price_range' + cacheBuster)
        .then(response => response.json())
        .then(data => {
            const ctxPriceRange = document.getElementById('priceRangeChart');
            if (ctxPriceRange && data.labels.length > 0 && data.data.some(d => d > 0)) {
                new Chart(ctxPriceRange, {
                    type: 'polarArea', // 采用极坐标图
                    data: {
                        labels: data.labels, // 细分的 4元一档标签
                        datasets: [{
                            label: '购买份数',
                            data: data.data,
                            // 提供一组颜色，方便区分不同的价格区间
                            backgroundColor: [
                                'rgba(255, 99, 132, 0.7)', // 0-4元
                                'rgba(54, 162, 235, 0.7)', // 4-8元
                                'rgba(255, 206, 86, 0.7)', // 8-12元
                                'rgba(75, 192, 192, 0.7)', // 12-16元
                                'rgba(153, 102, 255, 0.7)' // 16元以上
                            ],
                            hoverOffset: 4
                        }]
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false, // 关键：取消保持宽高比
                        scale: {
                            ticks: {
                                beginAtZero: true // 从中心点开始
                            }
                        },
                        plugins: {
                            title: {
                                display: true,
                                text: '近7天不同价格区间菜品购买量'
                            },
                            legend: {
                                position: 'right'
                            }
                        }
                    }
                });
            } else if (ctxPriceRange) {
                ctxPriceRange.closest('.chart-container').innerHTML = '<p class="text-secondary">暂无足够的菜品价格区间数据。</p>';
            }
        })
        .catch(error => console.error('获取价格区间偏好数据失败:', error));

// fetch(ratingUrl + cacheBuster)
//         .then(response => response.json())
//         .then(data => {
//             const ctxRating = document.getElementById('ratingDistributionChart');
//             // 确保有数据，且数据至少有一项评分次数大于 0
//             if (ctxRating && data.labels.length > 0 && data.data.some(d => d > 0)) {
//                 new Chart(ctxRating, {
//                     type: 'bar',
//                     data: {
//                         labels: data.labels, // 1星, 2星, 3星, 4星, 5星
//                         datasets: [{
//                             label: '评分次数',
//                             data: data.data,
//                             backgroundColor: [
//                                 '#e74c3c', // 1星 - 红色
//                                 '#e67e22', // 2星 - 橙色
//                                 '#f1c40f', // 3星 - 黄色
//                                 '#2ecc71', // 4星 - 绿色
//                                 '#3498db'  // 5星 - 蓝色
//                             ],
//                             borderColor: '#fff',
//                             borderWidth: 1
//                         }]
//                     },
//                     options: {
//                         responsive: true,
//                         maintainAspectRatio: false,
//                         plugins: {
//                             legend: { display: false },
//                             title: { display: true, text: '用户评分分布 (1-5 星)' }
//                         },
//                         scales: {
//                             y: { beginAtZero: true, title: { display: true, text: '评分次数' } },
//                             x: { title: { display: true, text: '星级' } }
//                         }
//                     }
//                 });
//             } else if (ctxRating) {
//                 ctxRating.closest('.chart-container').innerHTML = '<p class="text-secondary">暂无用户评分数据来生成图表。</p>';
//             }
//         })
//         .catch(error => console.error('获取评分分布数据失败:', error));


// --- 【新增图表 6: 评分排名 Top 10】 (水平柱状图 + 表格) ---
    async function renderRatingRanking() {
        const endpoint = '/api/analytics/rating_ranking';
        const chartId = 'ratingRankingChart';
        const title = '平均评分 Top 10 菜品';
        const tableContainerId = 'ratingRankingTableContainer';
        const loadingElement = document.getElementById('ratingRankingLoading');
        const cacheBuster = `?t=${new Date().getTime()}`; // 再次定义，以防万一

        if (loadingElement) {
            loadingElement.innerText = '正在加载评分排名数据...';
        }

        try {
            console.log(`[DEBUG] 正在请求 ${endpoint}`); // 调试语句

            const response = await fetch(endpoint + cacheBuster);

            if (!response.ok) {
                throw new Error(`网络请求失败，状态码: ${response.status}`);
            }

            const result = await response.json();
            const rankingData = result.ranking_data || [];

            if (rankingData.length === 0) {
                const chartContainer = document.getElementById(chartId).closest('.chart-container');
                if (chartContainer) {
                    chartContainer.innerHTML = `<p class="text-center p-4 text-gray-500">暂无 ${title} 数据。</p>`;
                }
                document.getElementById(tableContainerId).innerHTML = '<p class="text-gray-500">暂无评分排名数据。</p>';
                return;
            }

            // --- 渲染图表 ---
            const chartData = {
                labels: result.labels,
                datasets: [{
                    label: '平均评分 (1-5)',
                    data: result.data,
                    backgroundColor: 'rgba(255, 99, 132, 0.7)',
                    borderColor: 'rgba(255, 99, 132, 1)',
                    borderWidth: 1
                }]
            };

            const ctx = document.getElementById(chartId).getContext('2d');
            new Chart(ctx, {
                type: 'bar',
                data: chartData,
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    indexAxis: 'y',
                    plugins: {
                        title: {
                            display: true,
                            text: title,
                            font: { size: 16, weight: 'bold' }
                        }
                    },
                    scales: {
                        y: {
                            reverse: false
                        },
                        x: {
                            beginAtZero: true,
                            max: 5.0,
                            title: { display: true, text: '平均评分' }
                        }
                    }
                }
            });

            // --- 渲染表格 ---
            let tableHtml = `<table class="data-table">
                <thead>
                    <tr>
                        <th>排名</th>
                        <th>菜品名称</th>
                        <th>平均评分</th>
                        <th>评分次数</th>
                        <th>分类</th>
                    </tr>
                </thead>
                <tbody>`;

            rankingData.forEach((dish, index) => {
                const dishName = dish.dish_name || '未知菜品'; // 确保使用 dish_name
                tableHtml += `
                    <tr>
                        <td>${index + 1}</td>
                        <td>${dishName}</td>
                        <td>${dish.average_rating.toFixed(2)}</td>
                        <td>${dish.rating_count}</td>
                        <td>${dish.category}</td>
                    </tr>
                `;
            });
            tableHtml += `</tbody></table>`;

            // 移除加载提示，显示表格
            if (loadingElement) {
                loadingElement.remove();
            }
            document.getElementById(tableContainerId).innerHTML = tableHtml;

        } catch (error) {
            console.error(`Error fetching data for ${title}:`, error);

            // 显示错误信息
            const tableContainer = document.getElementById(tableContainerId);
            if (loadingElement) {
                loadingElement.remove();
            }
            if (tableContainer) {
                 tableContainer.innerHTML = `<p class="text-center p-4 text-red-500">加载 ${title} 失败。错误: ${error.message}</p>`;
            }
        }
    }

    // 立即调用新的评分排名渲染函数
    renderRatingRanking();
}