"""
Base Controller - Abstract base class for all API controllers
"""
from flask import jsonify
from functools import wraps
import logging

logger = logging.getLogger(__name__)

class BaseController:
    """Base controller with common utilities"""
    
    @staticmethod
    def success(data=None, message=None, status_code=200):
        """Return successful response"""
        response = {'status': 'success'}
        if message:
            response['message'] = message
        if data is not None:
            response['data'] = data
        return jsonify(response), status_code
    
    @staticmethod
    def error(error_msg, status_code=400, details=None):
        """Return error response"""
        response = {
            'status': 'error',
            'error': error_msg
        }
        if details:
            response['details'] = details
        return jsonify(response), status_code
    
    @staticmethod
    def paginated(items, total, page=1, page_size=50, message=None):
        """Return paginated response"""
        response = {
            'status': 'success',
            'data': items,
            'pagination': {
                'total': total,
                'page': page,
                'page_size': page_size,
                'pages': (total + page_size - 1) // page_size if page_size > 0 else 1
            }
        }
        if message:
            response['message'] = message
        return jsonify(response), 200
    
    @staticmethod
    def handle_error(func):
        """Decorator to handle common errors"""
        @wraps(func)
        def wrapper(*args, **kwargs):
            try:
                return func(*args, **kwargs)
            except ValueError as e:
                logger.error(f"Validation error: {str(e)}")
                return BaseController.error(f"Validation error: {str(e)}", 400)
            except KeyError as e:
                logger.error(f"Missing required field: {str(e)}")
                return BaseController.error(f"Missing required field: {str(e)}", 400)
            except Exception as e:
                logger.error(f"Unexpected error: {str(e)}")
                return BaseController.error(f"Internal server error: {str(e)}", 500)
        return wrapper
