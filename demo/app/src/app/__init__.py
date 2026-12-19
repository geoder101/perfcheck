"""Deterministic catalog-search demo service for perfcheck.

This package exposes a small HTTP service that renders a fixed product catalog,
applies deterministic search scoring, and publishes Prometheus metrics so the
``perfcheck`` collect/summarize/compare workflow can detect a simulated
regression. It is the self-contained application that ships in its own uv
project (``demo/app``) and runs in the catalog container.
"""
