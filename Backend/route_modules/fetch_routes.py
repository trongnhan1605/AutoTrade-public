from application.fetch import FetchRouteHandler
from controllers.auth_controller import AuthController


def register_fetch_routes(
    app,
    *,
    backend_dir,
    jobs,
    job_queue,
    queue_cv,
    enqueue_fetch_job,
    serialize_job,
    get_default_status_payload,
    select_status_job_locked,
):
    handler = FetchRouteHandler(
        backend_dir=backend_dir,
        jobs=jobs,
        job_queue=job_queue,
        queue_cv=queue_cv,
        enqueue_fetch_job=enqueue_fetch_job,
        serialize_job=serialize_job,
        get_default_status_payload=get_default_status_payload,
        select_status_job_locked=select_status_job_locked,
    )

    @app.route('/api/fetch-market-data', methods=['POST'])
    @AuthController.require_admin
    def fetch_market_data():
        return handler.fetch_market_data()

    @app.route('/api/fetch-status', methods=['GET'])
    @AuthController.require_admin
    def get_fetch_status():
        return handler.get_fetch_status()

    @app.route('/api/fetch-jobs/<job_id>', methods=['GET'])
    @AuthController.require_admin
    def get_fetch_job(job_id):
        return handler.get_fetch_job(job_id)

    @app.route('/api/latest-db-date', methods=['GET'])
    @AuthController.require_admin
    def get_latest_db_date():
        return handler.get_latest_db_date()

    @app.route('/api/earliest-db-date', methods=['GET'])
    @AuthController.require_admin
    def get_earliest_db_date():
        return handler.get_earliest_db_date()
