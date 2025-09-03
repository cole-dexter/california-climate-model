"""
Metrics collection for the climate model using Prometheus.
"""

from prometheus_client import Counter, Histogram, Gauge, Info, CollectorRegistry, generate_latest
from typing import Dict, Any, Optional
import time
from functools import wraps

from .logging import ClimateModelLogger


class ClimateModelMetrics:
    """Prometheus metrics for the climate model."""
    
    def __init__(self):
        self.logger = ClimateModelLogger("metrics")
        self.registry = CollectorRegistry()
        
        # API metrics
        self.api_requests_total = Counter(
            'climate_api_requests_total',
            'Total number of API requests',
            ['method', 'endpoint', 'status_code'],
            registry=self.registry
        )
        
        self.api_request_duration = Histogram(
            'climate_api_request_duration_seconds',
            'API request duration in seconds',
            ['method', 'endpoint'],
            registry=self.registry
        )
        
        # Climate simulation metrics
        self.simulations_total = Counter(
            'climate_simulations_total',
            'Total number of climate simulations',
            ['simulation_type', 'status'],
            registry=self.registry
        )
        
        self.simulation_duration = Histogram(
            'climate_simulation_duration_seconds',
            'Climate simulation duration in seconds',
            ['simulation_type'],
            registry=self.registry
        )
        
        self.simulation_points_processed = Counter(
            'climate_simulation_points_processed_total',
            'Total number of grid points processed',
            ['simulation_type'],
            registry=self.registry
        )
        
        # Fire risk assessment metrics
        self.fire_risk_assessments_total = Counter(
            'fire_risk_assessments_total',
            'Total number of fire risk assessments',
            ['risk_level', 'status'],
            registry=self.registry
        )
        
        self.fire_risk_assessment_duration = Histogram(
            'fire_risk_assessment_duration_seconds',
            'Fire risk assessment duration in seconds',
            registry=self.registry
        )
        
        # Worker metrics
        self.worker_tasks_total = Counter(
            'worker_tasks_total',
            'Total number of worker tasks',
            ['worker_type', 'queue', 'status'],
            registry=self.registry
        )
        
        self.worker_task_duration = Histogram(
            'worker_task_duration_seconds',
            'Worker task duration in seconds',
            ['worker_type', 'queue'],
            registry=self.registry
        )
        
        self.active_workers = Gauge(
            'active_workers_total',
            'Number of active workers',
            ['worker_type'],
            registry=self.registry
        )
        
        # Queue metrics
        self.queue_size = Gauge(
            'queue_size_total',
            'Number of tasks in queue',
            ['queue_name'],
            registry=self.registry
        )
        
        # System metrics
        self.memory_usage = Gauge(
            'memory_usage_bytes',
            'Memory usage in bytes',
            ['component'],
            registry=self.registry
        )
        
        self.cpu_usage = Gauge(
            'cpu_usage_percent',
            'CPU usage percentage',
            ['component'],
            registry=self.registry
        )
        
        # Model performance metrics
        self.model_accuracy = Gauge(
            'model_accuracy_score',
            'Model accuracy score',
            ['model_type'],
            registry=self.registry
        )
        
        self.model_prediction_time = Histogram(
            'model_prediction_duration_seconds',
            'Model prediction duration in seconds',
            ['model_type'],
            registry=self.registry
        )
        
        # Application info
        self.app_info = Info(
            'climate_model_info',
            'Climate model application information',
            registry=self.registry
        )
        
        # Set application info
        self.app_info.info({
            'version': '1.0.0',
            'name': 'california-climate-model',
            'description': 'Distributed climate modeling system for California weather and wildfire risk assessment'
        })
    
    def record_api_request(self, method: str, endpoint: str, status_code: int, duration: float):
        """Record API request metrics."""
        self.api_requests_total.labels(
            method=method,
            endpoint=endpoint,
            status_code=str(status_code)
        ).inc()
        
        self.api_request_duration.labels(
            method=method,
            endpoint=endpoint
        ).observe(duration)
    
    def record_simulation(self, simulation_type: str, status: str, duration: float, points_processed: int):
        """Record climate simulation metrics."""
        self.simulations_total.labels(
            simulation_type=simulation_type,
            status=status
        ).inc()
        
        self.simulation_duration.labels(
            simulation_type=simulation_type
        ).observe(duration)
        
        self.simulation_points_processed.labels(
            simulation_type=simulation_type
        ).inc(points_processed)
    
    def record_fire_risk_assessment(self, risk_level: str, status: str, duration: float):
        """Record fire risk assessment metrics."""
        self.fire_risk_assessments_total.labels(
            risk_level=risk_level,
            status=status
        ).inc()
        
        self.fire_risk_assessment_duration.observe(duration)
    
    def record_worker_task(self, worker_type: str, queue: str, status: str, duration: float):
        """Record worker task metrics."""
        self.worker_tasks_total.labels(
            worker_type=worker_type,
            queue=queue,
            status=status
        ).inc()
        
        self.worker_task_duration.labels(
            worker_type=worker_type,
            queue=queue
        ).observe(duration)
    
    def update_active_workers(self, worker_type: str, count: int):
        """Update active workers count."""
        self.active_workers.labels(worker_type=worker_type).set(count)
    
    def update_queue_size(self, queue_name: str, size: int):
        """Update queue size."""
        self.queue_size.labels(queue_name=queue_name).set(size)
    
    def update_memory_usage(self, component: str, usage_bytes: int):
        """Update memory usage."""
        self.memory_usage.labels(component=component).set(usage_bytes)
    
    def update_cpu_usage(self, component: str, usage_percent: float):
        """Update CPU usage."""
        self.cpu_usage.labels(component=component).set(usage_percent)
    
    def update_model_accuracy(self, model_type: str, accuracy: float):
        """Update model accuracy."""
        self.model_accuracy.labels(model_type=model_type).set(accuracy)
    
    def record_model_prediction(self, model_type: str, duration: float):
        """Record model prediction metrics."""
        self.model_prediction_time.labels(model_type=model_type).observe(duration)
    
    def get_metrics(self) -> str:
        """Get metrics in Prometheus format."""
        return generate_latest(self.registry).decode('utf-8')


# Global metrics instance
metrics = ClimateModelMetrics()


def track_api_request(func):
    """Decorator to track API request metrics."""
    @wraps(func)
    async def wrapper(*args, **kwargs):
        start_time = time.time()
        status_code = 200
        
        try:
            result = await func(*args, **kwargs)
            return result
        except Exception as e:
            status_code = 500
            raise
        finally:
            duration = time.time() - start_time
            # Extract method and endpoint from request if available
            method = "UNKNOWN"
            endpoint = "UNKNOWN"
            
            # Try to get request info from args
            for arg in args:
                if hasattr(arg, 'method') and hasattr(arg, 'url'):
                    method = arg.method
                    endpoint = arg.url.path
                    break
            
            metrics.record_api_request(method, endpoint, status_code, duration)
    
    return wrapper


def track_simulation(func):
    """Decorator to track simulation metrics."""
    @wraps(func)
    def wrapper(*args, **kwargs):
        start_time = time.time()
        simulation_type = "unknown"
        status = "success"
        points_processed = 0
        
        try:
            result = func(*args, **kwargs)
            
            # Try to extract simulation info from result
            if hasattr(result, 'simulation_id'):
                simulation_type = "climate"
            if hasattr(result, 'grid'):
                points_processed = len(result.grid.points)
            
            return result
        except Exception as e:
            status = "error"
            raise
        finally:
            duration = time.time() - start_time
            metrics.record_simulation(simulation_type, status, duration, points_processed)
    
    return wrapper


def track_fire_risk_assessment(func):
    """Decorator to track fire risk assessment metrics."""
    @wraps(func)
    def wrapper(*args, **kwargs):
        start_time = time.time()
        risk_level = "unknown"
        status = "success"
        
        try:
            result = func(*args, **kwargs)
            
            # Try to extract risk level from result
            if hasattr(result, 'risk_level'):
                risk_level = result.risk_level.value
            
            return result
        except Exception as e:
            status = "error"
            raise
        finally:
            duration = time.time() - start_time
            metrics.record_fire_risk_assessment(risk_level, status, duration)
    
    return wrapper


def track_worker_task(worker_type: str, queue: str):
    """Decorator to track worker task metrics."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            start_time = time.time()
            status = "success"
            
            try:
                result = func(*args, **kwargs)
                return result
            except Exception as e:
                status = "error"
                raise
            finally:
                duration = time.time() - start_time
                metrics.record_worker_task(worker_type, queue, status, duration)
        
        return wrapper
    return decorator
