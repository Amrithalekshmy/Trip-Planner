"""
Multi-stop route planning.

Finding the perfect order of N stops is the "travelling salesman problem", which
gets slow very fast. For trips (usually under 15 stops) a classic two-step
heuristic gets very close to optimal instantly:

  1. Nearest neighbour: from the start, always go to the closest unvisited stop.
  2. 2-opt: repeatedly reverse a section of the route if that makes it shorter.

The first stop stays fixed (it's where the traveller starts).
"""
from math import asin, cos, radians, sin, sqrt


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle distance between two (lat, lng) points in kilometres."""
    lat1, lng1, lat2, lng2 = map(radians, (a[0], a[1], b[0], b[1]))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


def route_length(points: list[tuple[float, float]], order: list[int]) -> float:
    return sum(haversine_km(points[order[i]], points[order[i + 1]]) for i in range(len(order) - 1))


def optimize_order(points: list[tuple[float, float]]) -> list[int]:
    n = len(points)
    if n <= 2:
        return list(range(n))

    # 1. nearest neighbour from stop 0
    order, left = [0], set(range(1, n))
    while left:
        last = points[order[-1]]
        nxt = min(left, key=lambda j: haversine_km(last, points[j]))
        order.append(nxt)
        left.remove(nxt)

    # 2. 2-opt improvement (keep index 0 fixed, open path: no return to start)
    improved = True
    while improved:
        improved = False
        for i in range(1, n - 1):
            for k in range(i + 1, n):
                candidate = order[:i] + order[i:k + 1][::-1] + order[k + 1:]
                if route_length(points, candidate) < route_length(points, order) - 1e-9:
                    order, improved = candidate, True
    return order


def legs(points: list[tuple[float, float]]) -> list[float]:
    """Distance of each leg in the current order."""
    return [round(haversine_km(points[i], points[i + 1]), 1) for i in range(len(points) - 1)]


def travel_hint(km: float) -> str:
    if km < 150:
        return "short drive / bus"
    if km < 600:
        return "train, bus or drive (half a day)"
    if km < 1200:
        return "long drive, overnight train or short flight"
    return "flight"
