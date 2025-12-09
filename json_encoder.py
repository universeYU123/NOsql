# json_encoder.py
import json
from datetime import datetime
from bson.objectid import ObjectId

class CustomJsonEncoder(json.JSONEncoder):
    """
    一个自定义的JSON编码器，用于处理datetime和ObjectId对象，
    将它们转换为JSON可序列化的格式。
    """
    def default(self, obj):
        if isinstance(obj, datetime):
            # 将datetime对象转换为ISO 8601格式的字符串
            return obj.isoformat()
        if isinstance(obj, ObjectId):
            # 将ObjectId对象转换为其字符串表示
            return str(obj)
        # 对于其他类型，使用默认的编码器行为
        return json.JSONEncoder.default(self, obj)