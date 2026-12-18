"""Contracts shared by all four domains.

This package is the only thing domains import from each other: the data types and
the Nexus Service definitions. Each domain implements its own Service; callers use
the definition, never the implementation.
"""
