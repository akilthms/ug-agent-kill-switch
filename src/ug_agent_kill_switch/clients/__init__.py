"""Low-level protocol clients shared by adapters.

A client knows how to talk to one external system or protocol (process spawning, transport, auth,
retries, connection lifecycle) and nothing about the domain. Adapters import clients; clients never
import adapters, services, ports, or domain code.
"""
