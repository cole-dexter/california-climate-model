"""
Setup script for California Climate Model.
"""

from pathlib import Path

from setuptools import setup, find_packages

with open("README.md", "r", encoding="utf-8") as fh:
    long_description = fh.read()

with open("requirements.txt", "r", encoding="utf-8") as fh:
    requirements = [
        line.strip()
        for line in fh
        if line.strip() and not line.startswith("#")
    ]

# Match the paths used by the API and the climate archives in a source checkout.
packages = find_packages(include=["src", "src.*"]) + ["data"]
package_data = {"data": ["*.json", "*.npz", "*.csv", "*/*.json", "*/*.csv", "*/*.csv.gz", "*/*.npz", "*/*.geojson"], "src.api": ["static/*.html"]}
if Path("frontend/dist/index.html").is_file():
    packages.append("frontend")
    package_data["frontend"] = ["dist/index.html", "dist/assets/*"]

setup(
    name="california-climate-model",
    version="4.0.0.dev0",
    author="Cole Dexter",
    description=(
        "Physics-based California climate simulation, atmospheric diagnostics, "
        "Canadian FWI wildfire risk assessment, and Rothermel fire spread modeling"
    ),
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/cole-dexter/california-climate-model",
    packages=packages,
    classifiers=[
        "Development Status :: 4 - Beta",
        "Intended Audience :: Science/Research",
        "License :: OSI Approved :: MIT License",
        "Operating System :: OS Independent",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.9",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Topic :: Scientific/Engineering :: Atmospheric Science",
        "Topic :: Scientific/Engineering :: Information Analysis",
    ],
    python_requires=">=3.9",
    install_requires=requirements,
    extras_require={
        "dev": [
            "pytest>=8.0.0",
            "pytest-asyncio>=0.23.0",
            "pytest-cov>=4.1.0",
            "ruff>=0.4.0",
            "mypy>=1.8.0",
        ],
    },
    entry_points={
        "console_scripts": [
            "climate-api=src.api.main:main",
            "california-climate=src.cli:cli",
        ],
    },
    package_data=package_data,
)
