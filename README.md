# California Climate Model

A sophisticated distributed climate modeling system for simulating California weather conditions and wildfire risk assessment. This project is designed to run on Kubernetes (k3s) for scalable distributed computing and provides comprehensive climate analysis capabilities.

## 🌟 Features

### Core Capabilities
- **Advanced Weather Simulation**: Sophisticated atmospheric physics modeling for California's diverse climate zones
- **Wildfire Risk Assessment**: Machine learning-based fire risk prediction using multiple environmental factors
- **Distributed Computing**: Scalable architecture using Celery, Redis, and Dask for parallel processing
- **Containerized Deployment**: Docker containers with Kubernetes orchestration
- **Real-time Monitoring**: Prometheus metrics, Grafana dashboards, and structured logging
- **RESTful API**: FastAPI-based interface for model interaction and results

### Climate Modeling Features
- **Multi-Zone Climate Simulation**: Coastal, Central Valley, Sierra Nevada, and Desert regions
- **Atmospheric Physics**: Temperature, humidity, pressure, wind, precipitation modeling
- **Seasonal Variations**: Diurnal and seasonal weather pattern simulation
- **Elevation Effects**: Topographic influence on weather patterns
- **Solar Radiation**: UV index and solar radiation calculations

### Fire Risk Assessment
- **Multi-Factor Analysis**: Temperature, humidity, wind, fuel moisture, vegetation density
- **Vegetation-Specific Modeling**: Chaparral, oak woodland, coniferous forest, grassland, desert shrub
- **Fire Spread Prediction**: Wind-driven fire spread modeling
- **Risk Level Classification**: Low, Moderate, High, Very High, Extreme risk levels
- **Recommendations Engine**: Automated fire management recommendations

## 🏗️ Architecture

The system consists of several microservices:

- **API Gateway**: FastAPI-based RESTful API with authentication and rate limiting
- **Climate Engine**: Core weather simulation and atmospheric modeling
- **Fire Risk Service**: Wildfire risk assessment and prediction algorithms
- **Data Service**: Meteorological data ingestion and processing
- **Worker Nodes**: Distributed computation workers for parallel processing
- **Monitoring Stack**: Prometheus, Grafana, and structured logging

## 🚀 Quick Start

### Prerequisites

- Python 3.9+
- Docker and Docker Compose
- Kubernetes cluster (k3s recommended)
- Redis server
- PostgreSQL database

### Local Development

1. **Clone the repository**
   ```bash
   git clone <repository-url>
   cd california-climate-model
   ```

2. **Install dependencies**
   ```bash
   make dev-install
   # or
   pip install -r requirements.txt
   ```

3. **Set up environment**
   ```bash
   cp env.example .env
   # Edit .env with your configuration
   ```

4. **Start services with Docker Compose**
   ```bash
   make run-docker
   # or
   docker-compose up -d
   ```

5. **Access the services**
   - API: http://localhost:8000
   - Flower (Celery monitoring): http://localhost:5555
   - Grafana: http://localhost:3000 (admin/admin)
   - Prometheus: http://localhost:9090

### Kubernetes Deployment

#### Standard Kubernetes

1. **Deploy to Kubernetes**
   ```bash
   make run-k8s
   # or
   chmod +x k8s/deploy.sh
   ./k8s/deploy.sh
   ```

2. **Check deployment status**
   ```bash
   kubectl get pods -n climate-model
   kubectl get services -n climate-model
   ```

3. **Access services**
   ```bash
   # Port forward to access services
   kubectl port-forward svc/climate-api-service 8000:8000 -n climate-model
   kubectl port-forward svc/climate-flower-service 5555:5555 -n climate-model
   ```

#### Proxmox k3s Deployment

For deployment on Proxmox with k3s:

1. **Quick Setup (Recommended)**
   ```bash
   cd proxmox
   chmod +x quick-setup.sh
   ./quick-setup.sh
   # Choose option 1 for full installation
   ```

2. **Manual Setup**
   ```bash
   # Set up k3s cluster on Proxmox
   # See proxmox/proxmox-setup.md for detailed setup instructions
   
   # Deploy to Proxmox k3s
   cd proxmox
   ./deploy-proxmox.sh
   ```

3. **Full Automated Installation**
   ```bash
   cd proxmox
   chmod +x install-california-climate-model.sh
   ./install-california-climate-model.sh
   ```

4. **Access services via LoadBalancer**
   - API: http://<loadbalancer-ip>:8000
   - Grafana: http://<loadbalancer-ip>:3000
   - Prometheus: http://<loadbalancer-ip>:9090

5. **Troubleshooting**
   ```bash
   # See proxmox/troubleshooting.md for common issues
   # Use /opt/monitor-cluster.sh for system status
   ```

## 📁 Project Structure

```
california-climate-model/
├── src/
│   ├── api/                 # FastAPI application
│   │   ├── main.py         # Main API application
│   │   ├── routes/         # API route modules
│   │   └── middleware.py   # Custom middleware
│   ├── climate/            # Core climate modeling
│   │   ├── models.py       # Data models
│   │   ├── weather_engine.py # Weather simulation
│   │   └── atmospheric_physics.py # Physics calculations
│   ├── fire_risk/          # Wildfire risk assessment
│   │   └── fire_risk_engine.py # Fire risk algorithms
│   ├── workers/            # Celery workers
│   │   ├── celery_app.py   # Celery configuration
│   │   ├── climate_worker.py # Climate simulation workers
│   │   └── fire_risk_worker.py # Fire risk workers
│   └── utils/              # Shared utilities
│       ├── config.py       # Configuration management
│       ├── logging.py      # Structured logging
│       └── metrics.py      # Prometheus metrics
├── k8s/                    # Kubernetes manifests
│   ├── namespace.yaml      # Namespace definition
│   ├── configmap.yaml      # Configuration
│   ├── secrets.yaml        # Secrets
│   ├── redis.yaml          # Redis deployment
│   ├── postgres.yaml       # PostgreSQL deployment
│   ├── api.yaml            # API deployment
│   ├── workers.yaml        # Worker deployments
│   ├── monitoring.yaml     # Monitoring stack
│   ├── deploy.sh           # Deployment script
│   └── undeploy.sh         # Cleanup script
├── proxmox/                # Proxmox k3s configurations
│   ├── configmap-proxmox.yaml # Proxmox-specific config
│   ├── api-proxmox.yaml    # API deployment for Proxmox
│   ├── workers-proxmox.yaml # Workers for Proxmox
│   ├── database-proxmox.yaml # Database config for Proxmox
│   ├── monitoring-proxmox.yaml # Monitoring for Proxmox
│   ├── storage/            # Storage configurations
│   │   └── longhorn.yaml   # Longhorn distributed storage
│   ├── networking/         # Network configurations
│   │   └── metallb.yaml    # MetalLB load balancer
│   ├── install-california-climate-model.sh # Full automated installation
│   ├── uninstall-california-climate-model.sh # Complete removal script
│   ├── quick-setup.sh      # Interactive setup script
│   ├── deploy-proxmox.sh   # Proxmox deployment script
│   ├── undeploy-proxmox.sh # Proxmox cleanup script
│   ├── SCRIPTS_README.md   # Scripts documentation
│   ├── proxmox-setup.md    # Proxmox setup guide
│   ├── troubleshooting.md  # Troubleshooting guide
│   └── DEPLOYMENT_SUMMARY.md # Deployment overview
├── docker/                 # Docker configurations
│   └── entrypoint.sh       # Container entrypoint
├── data/                   # Sample data and models
│   ├── california_weather_stations.json
│   ├── california_fire_history.json
│   └── california_climate_data.json
├── tests/                  # Test suite
├── requirements.txt        # Python dependencies
├── docker-compose.yml      # Docker Compose configuration
├── Dockerfile             # Docker image definition
├── Makefile               # Build and run commands
└── setup.py               # Python package setup
```

## 🔧 API Usage

### Climate Simulation

```bash
# Start a climate simulation
curl -X POST "http://localhost:8000/api/v1/climate/simulate-climate" \
  -H "Content-Type: application/json" \
  -d '{
    "simulation_id": "test-sim-001",
    "start_time": "2024-01-01T00:00:00",
    "duration_days": 7,
    "grid_resolution": 0.1
  }'

# Get weather forecast for a location
curl "http://localhost:8000/api/v1/climate/forecast/37.7749/-122.4194?hours=24"
```

### Fire Risk Assessment

```bash
# Assess fire risk for a location
curl -X POST "http://localhost:8000/api/v1/fire-risk/assess" \
  -H "Content-Type: application/json" \
  -d '{
    "latitude": 37.7749,
    "longitude": -122.4194,
    "elevation": 52.0,
    "temperature": 25.0,
    "humidity": 60.0,
    "pressure": 1013.25,
    "wind_speed": 5.0,
    "wind_direction": 180.0,
    "precipitation": 0.0,
    "cloud_cover": 30.0,
    "visibility": 15.0,
    "uv_index": 6.0
  }'

# Quick fire risk assessment
curl "http://localhost:8000/api/v1/fire-risk/quick-assessment/37.7749/-122.4194"
```

### Task Management

```bash
# Check task status
curl "http://localhost:8000/api/v1/tasks/{task_id}"

# List all tasks
curl "http://localhost:8000/api/v1/tasks/"

# Get worker status
curl "http://localhost:8000/api/v1/tasks/workers/status"
```

## 📊 Monitoring

### Prometheus Metrics

The system exposes comprehensive metrics at `/metrics`:

- `climate_api_requests_total` - API request counts
- `climate_simulations_total` - Simulation counts
- `fire_risk_assessments_total` - Fire risk assessment counts
- `worker_tasks_total` - Worker task counts
- `queue_size_total` - Queue sizes
- `memory_usage_bytes` - Memory usage
- `cpu_usage_percent` - CPU usage

### Grafana Dashboards

Pre-configured dashboards for:
- API performance metrics
- Worker performance and queue status
- Climate simulation metrics
- Fire risk assessment metrics
- System resource usage

## 🧪 Testing

```bash
# Run all tests
make test

# Run with coverage
pytest tests/ -v --cov=src --cov-report=html

# Run specific test modules
pytest tests/test_climate.py -v
pytest tests/test_fire_risk.py -v
```

## 🔍 Development

### Code Quality

```bash
# Format code
make format

# Run linting
make lint

# Type checking
mypy src/
```

### Adding New Features

1. **Climate Models**: Add new models in `src/climate/`
2. **Fire Risk Algorithms**: Extend `src/fire_risk/fire_risk_engine.py`
3. **API Endpoints**: Add routes in `src/api/routes/`
4. **Workers**: Create new workers in `src/workers/`

## 🌍 California Climate Zones

The model supports four distinct climate zones:

1. **Coastal**: Mediterranean climate with mild, wet winters
2. **Central Valley**: Hot, dry summers and cool, wet winters
3. **Sierra Nevada**: Mountain climate with elevation effects
4. **Desert**: Hot, arid climate with extreme temperature variations

## 🔥 Fire Risk Factors

The fire risk assessment considers:

- **Meteorological**: Temperature, humidity, wind speed/direction, precipitation
- **Fuel Conditions**: Moisture content, vegetation density, fuel load
- **Topographic**: Elevation, slope angle, aspect
- **Environmental**: Drought index, seasonal patterns
- **Vegetation Type**: Species-specific flammability characteristics

## 📈 Performance

- **API Response Time**: < 100ms for simple requests
- **Simulation Throughput**: 1000+ grid points per minute
- **Worker Scalability**: Horizontal scaling with Kubernetes
- **Memory Usage**: ~1GB per worker, ~512MB per API instance
- **Storage**: PostgreSQL for persistent data, Redis for caching

## 🛡️ Security

- **API Authentication**: JWT-based authentication (configurable)
- **Input Validation**: Pydantic models for request validation
- **Rate Limiting**: Configurable rate limits per endpoint
- **Secrets Management**: Kubernetes secrets for sensitive data
- **Network Security**: Service mesh with TLS encryption

## 📝 License

MIT License - see LICENSE file for details.

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests
5. Submit a pull request

## 📞 Support

- **Documentation**: See `/docs` endpoint for API documentation
- **Issues**: Report bugs and feature requests via GitHub issues
- **Monitoring**: Use Grafana dashboards for system health
- **Logs**: Structured JSON logs for debugging

## 🔮 Future Enhancements

- **Machine Learning**: Enhanced ML models for weather prediction
- **Real-time Data**: Integration with live weather stations
- **Mobile API**: Mobile-optimized endpoints
- **Advanced Analytics**: Time series analysis and trend prediction
- **Multi-Region**: Support for other geographic regions