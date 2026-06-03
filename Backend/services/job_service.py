"""
Job Service - Handle fetch job queue and status management
Replaces: create_fetch_job(), update_job_status(), get_job_status(), etc.
"""
from typing import List, Dict, Optional, Tuple
from datetime import datetime
from enum import Enum
import logging
from utils.time_utils import hcm_now, hcm_now_naive

logger = logging.getLogger(__name__)

class JobStatus(Enum):
    """Job status enumeration"""
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"

class JobService:
    """Service for managing background job queue"""
    
    def __init__(self):
        """Initialize job service"""
        self.jobs = {}  # In-memory job storage (would use DB in production)
        self.active_jobs = set()
    
    def create_fetch_job(self,
                        symbol: str,
                        interval: str,
                        start_date: datetime,
                        end_date: datetime,
                        priority: int = 5) -> Tuple[bool, str]:
        """
        Create new fetch job
        
        Args:
            symbol: Trading pair
            interval: Candle interval
            start_date: Fetch start date
            end_date: Fetch end date
            priority: Job priority (1-10, higher = more urgent)
        
        Returns:
            Tuple of (success: bool, job_id: str)
        """
        try:
            job_id = f"{symbol}_{interval}_{int(hcm_now().timestamp())}"
            
            job = {
                'job_id': job_id,
                'symbol': symbol,
                'interval': interval,
                'start_date': start_date,
                'end_date': end_date,
                'priority': priority,
                'status': JobStatus.PENDING.value,
                'created_at': hcm_now_naive(),
                'started_at': None,
                'completed_at': None,
                'message': 'Pending execution',
                'result': None,
            }
            
            self.jobs[job_id] = job
            logger.info(f"Created job {job_id}")
            
            return True, job_id
        
        except Exception as e:
            logger.error(f"Failed to create job: {str(e)}")
            return False, ""
    
    def update_job_status(self,
                         job_id: str,
                         status: JobStatus,
                         message: str = None,
                         result: Dict = None) -> bool:
        """Update job status"""
        try:
            if job_id not in self.jobs:
                logger.warning(f"Job {job_id} not found")
                return False
            
            job = self.jobs[job_id]
            job['status'] = status.value
            
            if message:
                job['message'] = message
            
            if result:
                job['result'] = result
            
            if status == JobStatus.RUNNING and not job['started_at']:
                job['started_at'] = hcm_now_naive()
                self.active_jobs.add(job_id)
            
            elif status in [JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED]:
                job['completed_at'] = hcm_now_naive()
                self.active_jobs.discard(job_id)
            
            logger.info(f"Job {job_id} status: {status.value}")
            return True
        
        except Exception as e:
            logger.error(f"Failed to update job status: {str(e)}")
            return False
    
    def get_job_status(self, job_id: str) -> Optional[Dict]:
        """Get job status and details"""
        return self.jobs.get(job_id)
    
    def get_pending_jobs(self, limit: int = 10) -> List[Dict]:
        """Get pending jobs ordered by priority"""
        pending = [
            job for job in self.jobs.values()
            if job['status'] == JobStatus.PENDING.value
        ]
        pending.sort(key=lambda x: x['priority'], reverse=True)
        return pending[:limit]
    
    def get_active_jobs(self) -> List[Dict]:
        """Get currently running jobs"""
        return [
            self.jobs[job_id] for job_id in self.active_jobs
            if job_id in self.jobs
        ]
    
    def get_all_jobs(self, status: Optional[str] = None, limit: int = 100) -> List[Dict]:
        """Get all jobs, optionally filtered by status"""
        jobs = list(self.jobs.values())
        
        if status:
            jobs = [j for j in jobs if j['status'] == status]
        
        jobs.sort(key=lambda x: x['created_at'], reverse=True)
        return jobs[:limit]
    
    def cancel_job(self, job_id: str) -> bool:
        """Cancel pending/running job"""
        try:
            if job_id not in self.jobs:
                return False
            
            job = self.jobs[job_id]
            
            if job['status'] not in [JobStatus.PENDING.value, JobStatus.RUNNING.value]:
                logger.warning(f"Cannot cancel job {job_id} with status {job['status']}")
                return False
            
            return self.update_job_status(job_id, JobStatus.CANCELLED, "Cancelled by user")
        
        except Exception as e:
            logger.error(f"Failed to cancel job: {str(e)}")
            return False
    
    def cleanup_old_jobs(self, days: int = 7) -> int:
        """Remove jobs older than N days"""
        try:
            cutoff = hcm_now().timestamp() - (days * 86400)
            old_job_ids = [
                job_id for job_id, job in self.jobs.items()
                if float(job.get('created_ts') or job['created_at'].timestamp()) < cutoff
            ]
            
            for job_id in old_job_ids:
                del self.jobs[job_id]
            
            logger.info(f"Cleaned up {len(old_job_ids)} old jobs")
            return len(old_job_ids)
        
        except Exception as e:
            logger.error(f"Failed to cleanup jobs: {str(e)}")
            return 0
