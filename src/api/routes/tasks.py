"""
Task management API endpoints.
"""

from fastapi import APIRouter, HTTPException, Query
from datetime import datetime
from typing import Dict, Any, List, Optional
from celery.result import AsyncResult

from ...workers.celery_app import celery_app
from ...utils.logging import ClimateModelLogger

router = APIRouter()
logger = ClimateModelLogger("tasks_api")


@router.get("/{task_id}")
async def get_task_status(task_id: str) -> Dict[str, Any]:
    """
    Get the status of a specific task.
    
    Args:
        task_id: Task identifier
        
    Returns:
        Task status and result information
    """
    try:
        # Get task result
        result = AsyncResult(task_id, app=celery_app)
        
        response = {
            "task_id": task_id,
            "status": result.status,
            "created_at": result.date_done.isoformat() if result.date_done else None
        }
        
        if result.status == "PENDING":
            response["message"] = "Task is waiting to be processed"
        elif result.status == "PROGRESS":
            response["message"] = "Task is currently being processed"
            response["progress"] = result.info
        elif result.status == "SUCCESS":
            response["message"] = "Task completed successfully"
            response["result"] = result.result
        elif result.status == "FAILURE":
            response["message"] = "Task failed"
            response["error"] = str(result.info)
        else:
            response["message"] = f"Task status: {result.status}"
        
        return response
        
    except Exception as e:
        logger.log_error(e, {"task_id": task_id})
        raise HTTPException(status_code=500, detail=f"Failed to get task status: {str(e)}")


@router.get("/")
async def list_tasks(
    status: Optional[str] = Query(default=None, description="Filter by task status"),
    limit: int = Query(default=50, ge=1, le=1000, description="Maximum number of tasks to return")
) -> Dict[str, Any]:
    """
    List recent tasks with optional status filtering.
    
    Args:
        status: Optional status filter (PENDING, PROGRESS, SUCCESS, FAILURE)
        limit: Maximum number of tasks to return
        
    Returns:
        List of tasks with their status information
    """
    try:
        # Get active tasks
        inspect = celery_app.control.inspect()
        active_tasks = inspect.active()
        
        # Get scheduled tasks
        scheduled_tasks = inspect.scheduled()
        
        # Get reserved tasks
        reserved_tasks = inspect.reserved()
        
        # Combine all task information
        all_tasks = []
        
        # Process active tasks
        if active_tasks:
            for worker, tasks in active_tasks.items():
                for task in tasks:
                    task_info = {
                        "task_id": task["id"],
                        "name": task["name"],
                        "worker": worker,
                        "status": "PROGRESS",
                        "args": task.get("args", []),
                        "kwargs": task.get("kwargs", {}),
                        "time_start": task.get("time_start")
                    }
                    all_tasks.append(task_info)
        
        # Process scheduled tasks
        if scheduled_tasks:
            for worker, tasks in scheduled_tasks.items():
                for task in tasks:
                    task_info = {
                        "task_id": task["id"],
                        "name": task["name"],
                        "worker": worker,
                        "status": "PENDING",
                        "args": task.get("args", []),
                        "kwargs": task.get("kwargs", {}),
                        "eta": task.get("eta")
                    }
                    all_tasks.append(task_info)
        
        # Process reserved tasks
        if reserved_tasks:
            for worker, tasks in reserved_tasks.items():
                for task in tasks:
                    task_info = {
                        "task_id": task["id"],
                        "name": task["name"],
                        "worker": worker,
                        "status": "PENDING",
                        "args": task.get("args", []),
                        "kwargs": task.get("kwargs", {})
                    }
                    all_tasks.append(task_info)
        
        # Apply status filter
        if status:
            all_tasks = [task for task in all_tasks if task["status"] == status.upper()]
        
        # Limit results
        all_tasks = all_tasks[:limit]
        
        return {
            "tasks": all_tasks,
            "total_count": len(all_tasks),
            "status_filter": status,
            "limit": limit
        }
        
    except Exception as e:
        logger.log_error(e, {"status": status, "limit": limit})
        raise HTTPException(status_code=500, detail=f"Failed to list tasks: {str(e)}")


@router.delete("/{task_id}")
async def cancel_task(task_id: str) -> Dict[str, Any]:
    """
    Cancel a pending or running task.
    
    Args:
        task_id: Task identifier
        
    Returns:
        Cancellation result
    """
    try:
        # Get task result
        result = AsyncResult(task_id, app=celery_app)
        
        if result.status in ["SUCCESS", "FAILURE"]:
            raise HTTPException(
                status_code=400,
                detail="Cannot cancel completed task"
            )
        
        # Revoke the task
        celery_app.control.revoke(task_id, terminate=True)
        
        logger.logger.info(
            "Task cancelled",
            task_id=task_id,
            previous_status=result.status
        )
        
        return {
            "task_id": task_id,
            "status": "CANCELLED",
            "message": "Task has been cancelled"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.log_error(e, {"task_id": task_id})
        raise HTTPException(status_code=500, detail=f"Failed to cancel task: {str(e)}")


@router.get("/workers/status")
async def get_workers_status() -> Dict[str, Any]:
    """
    Get status of all Celery workers.
    
    Returns:
        Worker status information
    """
    try:
        inspect = celery_app.control.inspect()
        
        # Get worker stats
        stats = inspect.stats()
        
        # Get active workers
        active_workers = inspect.active()
        
        # Get registered workers
        registered_workers = inspect.registered()
        
        # Process worker information
        workers = []
        if stats:
            for worker_name, worker_stats in stats.items():
                worker_info = {
                    "name": worker_name,
                    "status": "online",
                    "active_tasks": len(active_workers.get(worker_name, [])),
                    "registered_tasks": len(registered_workers.get(worker_name, [])),
                    "stats": worker_stats
                }
                workers.append(worker_info)
        
        return {
            "workers": workers,
            "total_workers": len(workers),
            "online_workers": len([w for w in workers if w["status"] == "online"]),
            "total_active_tasks": sum(w["active_tasks"] for w in workers)
        }
        
    except Exception as e:
        logger.log_error(e, {"endpoint": "get_workers_status"})
        raise HTTPException(status_code=500, detail=f"Failed to get workers status: {str(e)}")


@router.post("/workers/restart")
async def restart_workers() -> Dict[str, Any]:
    """
    Restart all Celery workers.
    This is useful for applying configuration changes.
    
    Returns:
        Restart result
    """
    try:
        # Send restart signal to all workers
        celery_app.control.broadcast('shutdown')
        
        logger.logger.info("Workers restart requested")
        
        return {
            "status": "success",
            "message": "Workers restart signal sent",
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.log_error(e, {"endpoint": "restart_workers"})
        raise HTTPException(status_code=500, detail=f"Failed to restart workers: {str(e)}")


@router.get("/queues/status")
async def get_queues_status() -> Dict[str, Any]:
    """
    Get status of all task queues.
    
    Returns:
        Queue status information
    """
    try:
        # Get queue information from Redis
        import redis
        from ...utils.config import config
        
        r = redis.from_url(config.redis_url)
        
        # Get queue lengths
        queues = {
            "default": r.llen("celery"),
            "climate": r.llen("climate"),
            "fire_risk": r.llen("fire_risk"),
            "data": r.llen("data")
        }
        
        total_queued = sum(queues.values())
        
        return {
            "queues": queues,
            "total_queued_tasks": total_queued,
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.log_error(e, {"endpoint": "get_queues_status"})
        raise HTTPException(status_code=500, detail=f"Failed to get queues status: {str(e)}")


@router.post("/purge")
async def purge_tasks(
    queue: Optional[str] = Query(default=None, description="Queue to purge (default: all queues)")
) -> Dict[str, Any]:
    """
    Purge all tasks from specified queue(s).
    
    Args:
        queue: Optional queue name to purge (default: all queues)
        
    Returns:
        Purge result
    """
    try:
        if queue:
            # Purge specific queue
            celery_app.control.purge()
            purged_queues = [queue]
        else:
            # Purge all queues
            celery_app.control.purge()
            purged_queues = ["default", "climate", "fire_risk", "data"]
        
        logger.logger.info(
            "Tasks purged",
            queues=purged_queues
        )
        
        return {
            "status": "success",
            "message": f"Tasks purged from queues: {', '.join(purged_queues)}",
            "purged_queues": purged_queues,
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.log_error(e, {"queue": queue})
        raise HTTPException(status_code=500, detail=f"Failed to purge tasks: {str(e)}")
