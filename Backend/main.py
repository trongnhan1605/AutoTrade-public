#!/usr/bin/env python3
"""
================================================================================
                    AUTOTRADE UNIFIED SERVER - MAIN
================================================================================
Single entry point to run both Frontend and Backend on Port 5000

Structure:
  - main.py (this file) - Entry point only
  - config.py - Configuration and utilities
  - routes.py - All API routes
  - dist/ - Frontend static files (built with: npm.cmd run build on Windows)

Usage:
  python main.py
================================================================================
"""
from flask import Flask, send_from_directory, render_template_string, request
from flask_cors import CORS
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
import logging
import sys
from pathlib import Path

# Force real-time console logs in VS Code terminal.
try:
    sys.stdout.reconfigure(line_buffering=True)
    sys.stderr.reconfigure(line_buffering=True)
except Exception:
    pass

# Import helpers
from config import (
    get_config,
    get_backend_dir,
    get_frontend_dist_dir,
    create_fetch_status,
    StatusCapture
)
from routes import init_routes

# ============================================================================
# SETUP LOGGING
# ============================================================================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(message)s'
)
logger = logging.getLogger(__name__)
werkzeug_logger = logging.getLogger('werkzeug')

class _FetchStatusFilter(logging.Filter):
    def filter(self, record):
        msg = record.getMessage()
        return '/api/fetch-status' not in msg

werkzeug_logger.addFilter(_FetchStatusFilter())

# ============================================================================
# INITIALIZE FLASK APP
# ============================================================================
backend_dir = get_backend_dir()
dist_dir = get_frontend_dist_dir()
runtime_config = get_config()

app = Flask(
    __name__,
    static_folder=str(dist_dir),
    static_url_path='/static'
)
app.config['DEBUG'] = runtime_config['DEBUG']
app.config['SECRET_KEY'] = runtime_config['SECRET_KEY']
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = runtime_config['SESSION_COOKIE_SAMESITE']
app.config['SESSION_COOKIE_SECURE'] = runtime_config['SESSION_COOKIE_SECURE']
app.config['MAX_CONTENT_LENGTH'] = runtime_config['MAX_CONTENT_LENGTH']
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
CORS(
    app,
    resources={r"/api/*": {"origins": runtime_config['CORS_ORIGINS']}},
    methods=['GET', 'POST', 'OPTIONS', 'PUT', 'DELETE'],
    allow_headers=['Content-Type', 'Authorization', 'X-Requested-With'],
    supports_credentials=True,
    max_age=3600
)

# ============================================================================
# GLOBAL STATE
# ============================================================================
fetch_status = create_fetch_status()
status_capture = StatusCapture(fetch_status)

# ============================================================================
# INITIALIZE API ROUTES
# ============================================================================
init_routes(app, fetch_status, status_capture, str(backend_dir))

# ============================================================================
# FRONTEND ROUTES (Serve static files)
# ============================================================================

@app.route('/')
def serve_index():
    """Serve index.html"""
    index_file = dist_dir / 'index.html'
    
    if index_file.exists():
        return send_from_directory(str(dist_dir), 'index.html')
    else:
        return render_template_string('''
        <!DOCTYPE html>
        <html>
        <head>
            <title>AutoTrade - Setup Required</title>
            <style>
                body { font-family: Arial; text-align: center; padding: 50px; }
                .error { color: #d32f2f; }
                .info { color: #666; margin: 20px 0; }
                code { background: #f5f5f5; padding: 10px; display: block; margin: 20px 0; }
            </style>
        </head>
        <body>
            <h1 class="error">Frontend Not Built</h1>
            <p class="info">Please build the frontend first:</p>
            <code>npm.cmd run build</code>
            <p class="info">Then restart the server.</p>
        </body>
        </html>
        '''), 404

@app.route('/<path:filename>')
def serve_static(filename):
    """Serve static files"""
    file_path = dist_dir / filename
    
    if file_path.exists() and file_path.is_file():
        return send_from_directory(str(dist_dir), filename)
    
    # For SPA, serve index.html for unknown routes
    index_file = dist_dir / 'index.html'
    if index_file.exists():
        return send_from_directory(str(dist_dir), 'index.html')
    
    return {'error': 'File not found'}, 404

@app.errorhandler(404)
def not_found(e):
    """Handle 404 by serving index.html"""
    index_file = dist_dir / 'index.html'
    if index_file.exists():
        return send_from_directory(str(dist_dir), 'index.html')
    return {'error': 'Not found'}, 404

# ============================================================================
# ERROR HANDLERS
# ============================================================================

@app.errorhandler(500)
def server_error(e):
    """Handle 500 errors"""
    logger.error(f"Server error: {e}")
    return {'error': 'Internal server error'}, 500

@app.errorhandler(Exception)
def handle_exception(e):
    """Handle unexpected exceptions"""
    if isinstance(e, HTTPException):
        return {'error': e.description}, e.code
    logger.exception("Unhandled exception")
    if app.config.get('DEBUG'):
        return {'error': str(e)}, 500
    return {'error': 'Internal server error'}, 500

@app.after_request
def add_security_headers(response):
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'DENY')
    response.headers.setdefault('Referrer-Policy', 'no-referrer')
    response.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=(), payment=()')
    response.headers.setdefault(
        'Content-Security-Policy',
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
    )
    if request.is_secure or request.headers.get('X-Forwarded-Proto', '').lower() == 'https':
        response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000; includeSubDomains')
    return response

# ============================================================================
# STARTUP & SHUTDOWN
# ============================================================================

@app.before_request
def log_request():
    """Log incoming requests"""
    if not request.path.startswith('/static'):
        logger.debug(f"{request.method} {request.path}")

@app.teardown_appcontext
def shutdown(exception=None):
    """Cleanup on shutdown"""
    if exception:
        logger.error(f"Shutdown: {exception}")

# ============================================================================
# MAIN
# ============================================================================

if __name__ == '__main__':
    port = runtime_config['PORT']
    host = runtime_config['HOST']
    
    print("\n" + "="*80)
    print("  AUTOTRADE UNIFIED SERVER")
    print("="*80)
    print(f"\n[OK] Backend Dir:  {backend_dir}")
    print(f"[OK] Frontend Dir: {dist_dir}")
    print(f"\n[OK] Running on:   http://{host}:{port}")
    print(f"[OK] Frontend:     http://localhost:{port}")
    print(f"[OK] API:          http://localhost:{port}/api")
    print(f"\nPress Ctrl+C to stop\n")
    
    try:
        app.run(
            host=host,
            port=port,
            debug=runtime_config['DEBUG'],
            use_reloader=runtime_config['DEBUG']
        )
    except KeyboardInterrupt:
        print("\n\n[OK] Server stopped")
        sys.exit(0)
    except Exception as e:
        logger.error(f"Failed to start server: {e}")
        sys.exit(1)
