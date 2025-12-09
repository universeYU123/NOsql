// static/js/rating_logic.js

document.addEventListener('DOMContentLoaded', function() {
    const form = document.getElementById('rateDishForm');
    if (!form) return;

    const dishId = form.getAttribute('data-dish-id');
    const stars = form.querySelectorAll('.star');
    const feedback = document.getElementById('ratingFeedback');
    const statusSpan = document.getElementById('ratingStatus');
    let selectedRating = 0;

    // --- 星星交互逻辑 ---
    stars.forEach(star => {
        star.addEventListener('click', function() {
            selectedRating = parseInt(this.getAttribute('data-rating'));
            updateStars(selectedRating);
            feedback.textContent = `您选择了 ${selectedRating} 星。`;
            statusSpan.textContent = ''; // 清除状态消息
        });

        // 悬停效果
        star.addEventListener('mouseover', function() {
            const hoverRating = parseInt(this.getAttribute('data-rating'));
            updateStars(hoverRating, true);
        });

        // 悬停离开，恢复到选中状态
        star.addEventListener('mouseout', function() {
            updateStars(selectedRating);
        });
    });

    /**
     * @description 更新星星的视觉状态
     * @param {number} currentRating 当前的评分值
     * @param {boolean} isHover 是否为悬停状态
     */
    function updateStars(currentRating, isHover = false) {
        stars.forEach(star => {
            const starRating = parseInt(star.getAttribute('data-rating'));
            if (isHover) {
                // 悬停状态下，只填充等于或小于悬停值的星星
                star.textContent = starRating <= currentRating ? '★' : '☆';
            } else {
                // 选中状态下，只填充等于或小于选中值的星星
                star.textContent = starRating <= currentRating ? '★' : '☆';
            }
        });
    }


    // --- 表单提交逻辑 (AJAX) ---
    form.addEventListener('submit', function(e) {
        e.preventDefault();

        if (selectedRating === 0) {
            alert('请先选择星级 (1-5 星)！');
            return;
        }

        statusSpan.textContent = '提交中...';

        fetch('/api/rate_dish', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                dish_id: dishId,
                rating: selectedRating
            })
        })
        .then(response => {
            if (!response.ok) {
                // 如果后端返回错误 (如 400, 500)
                return response.json().then(err => { throw new Error(err.error || '提交失败'); });
            }
            return response.json();
        })
        .then(data => {
            statusSpan.style.color = '#27ae60';
            statusSpan.textContent = `✅ 评分 ${selectedRating} 星提交成功!`;
            // 提醒用户刷新页面查看最新平均分
            setTimeout(() => {
                 statusSpan.textContent = "请刷新页面查看最新的平均评分和推荐结果";
                 statusSpan.style.color = '#e67e22';
            }, 3000);

            // 评分成功后，可以重置选中状态或保持
            // selectedRating = 0;
            // updateStars(0);

        })
        .catch(error => {
            console.error('评分提交失败:', error);
            statusSpan.style.color = '#e74c3c';
            statusSpan.textContent = `❌ 提交失败: ${error.message}`;
        });
    });
});