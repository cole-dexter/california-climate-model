"""
Setup script for California Climate Model.
"""

from setuptools import setup, find_packages

with open("README.md", "r", encoding="utf-8") as fh:
    long_description = fh.read()

with open("requirements.txt", "r", encoding="utf-8") as fh:
    requirements = [line.strip() for line in fh if line.strip() and not line.startswith("#")]

setup(
    name="california-climate-model",
    version="1.0.0",
    author="Climate Model Team",
    author_email="team@climate-model.com",
    description="Distributed climate modeling system for California weather and wildfire risk assessment",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/your-org/california-climate-model",
    packages=find_packages(),
    classifiers=[
        "Development Status :: 4 - Beta",
        "Intended Audience :: Science/Research",
        "License :: OSI Approved :: MIT License",
        "Operating System :: OS Independent",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.9",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Topic :: Scientific/Engineering :: Atmospheric Science",
        "Topic :: Scientific/Engineering :: Information Analysis",
    ],
    python_requires=">=3.9",
    install_requires=requirements,
    extras_require={
        "dev": [
            "pytest>=7.4.0",
            "pytest-asyncio>=0.21.1",
            "pytest-cov>=4.1.0",
            "black>=23.7.0",
            "flake8>=6.0.0",
            "mypy>=1.5.1",
        ],
        "monitoring": [
            "prometheus-client>=0.17.1",
            "grafana-api>=1.0.3",
        ],
    },
    entry_points={
        "console_scripts": [
            "climate-api=src.api.main:main",
            "climate-worker=src.workers.celery_app:main",
        ],
    },
    include_package_data=True,
    package_data={
        "": ["data/*.json", "docker/*", "k8s/*"],
    },
)
