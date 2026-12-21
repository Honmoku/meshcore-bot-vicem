#!/usr/bin/env python3
"""VicEmergency regional warning and incident relay for MeshCore.

This is a local MeshCore Bot service plugin. It posts to channel messages only;
it does not send direct messages. Events are matched to MeshCore region polygons
from meshcore_regions.geojson using GeoJSON properties.id as the flood scope.
"""
from __future__ import annotations

import asyncio
import hashlib
import html
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from modules.service_plugins.base_service import BaseServicePlugin


FEED_URL = "https://emergency.vic.gov.au/public/events-geojson.json"
DEFAULT_POLL_SECONDS = 120
TX_INTERVAL_SECONDS = 60.0

# All VicEmergency alerts go to one configurable MeshCore channel.
DEFAULT_ALERT_CHANNEL = "#alert"
DEFAULT_MESHCORE_REGION = "gippsland"


def _point_in_ring(point: tuple[float, float], ring: list[list[float]]) -> bool:
    """Ray-casting point test; point/ring coordinates are lon, lat."""
    x, y = point
    inside = False
    if len(ring) < 4:
        return False
    j = len(ring) - 1
    for i, coord in enumerate(ring):
        xi, yi = float(coord[0]), float(coord[1])
        xj, yj = float(ring[j][0]), float(ring[j][1])
        # Treat a point on an edge as inside.
        cross = (x - xi) * (yj - yi) - (y - yi) * (xj - xi)
        if abs(cross) < 1e-10 and min(xi, xj) - 1e-10 <= x <= max(xi, xj) + 1e-10 and min(yi, yj) - 1e-10 <= y <= max(yi, yj) + 1e-10:
            return True
        if ((yi > y) != (yj > y)) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-30) + xi:
            inside = not inside
        j = i
    return inside


def _point_in_polygon(point: tuple[float, float], polygon: list[list[list[float]]]) -> bool:
    if not polygon or not _point_in_ring(point, polygon[0]):
        return False
    return not any(_point_in_ring(point, hole) for hole in polygon[1:])


def _segments_intersect(a, b, c, d) -> bool:
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    def on_segment(p, q, r):
        return (min(p[0], r[0]) - 1e-10 <= q[0] <= max(p[0], r[0]) + 1e-10
                and min(p[1], r[1]) - 1e-10 <= q[1] <= max(p[1], r[1]) + 1e-10)
    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    if ((o1 > 0 > o2) or (o2 > 0 > o1)) and ((o3 > 0 > o4) or (o4 > 0 > o3)):
        return True
    return ((abs(o1) < 1e-10 and on_segment(a, c, b)) or
            (abs(o2) < 1e-10 and on_segment(a, d, b)) or
            (abs(o3) < 1e-10 and on_segment(c, a, d)) or
            (abs(o4) < 1e-10 and on_segment(c, b, d)))


def _polygon_intersects(a: list[list[list[float]]], b: list[list[list[float]]]) -> bool:
    """Return whether two polygons overlap or touch (outer rings + holes)."""
    if not a or not b:
        return False
    # A vertex inside the other polygon is sufficient unless it is in a hole.
    if any(_point_in_polygon((float(p[0]), float(p[1])), b) for p in a[0]):
        return True
    if any(_point_in_polygon((float(p[0]), float(p[1])), a) for p in b[0]):
        return True
    for ring_a in a:
        for ring_b in b:
            for i in range(len(ring_a) - 1):
                p1 = (float(ring_a[i][0]), float(ring_a[i][1]))
                p2 = (float(ring_a[i + 1][0]), float(ring_a[i + 1][1]))
                for j in range(len(ring_b) - 1):
                    q1 = (float(ring_b[j][0]), float(ring_b[j][1]))
                    q2 = (float(ring_b[j + 1][0]), float(ring_b[j + 1][1]))
                    if _segments_intersect(p1, p2, q1, q2):
                        return True
    return False


def _geometry_parts(geometry: dict | None) -> tuple[list, list]:
    """Extract Point coordinates and Polygon coordinate arrays recursively."""
    points: list[list[float]] = []
    polygons: list[list] = []
    if not isinstance(geometry, dict):
        return points, polygons
    kind = geometry.get("type")
    coords = geometry.get("coordinates")
    if kind == "Point" and isinstance(coords, list) and len(coords) >= 2:
        points.append(coords)
    elif kind == "MultiPoint" and isinstance(coords, list):
        points.extend(c for c in coords if isinstance(c, list) and len(c) >= 2)
    elif kind == "Polygon" and isinstance(coords, list):
        polygons.append(coords)
    elif kind == "MultiPolygon" and isinstance(coords, list):
        polygons.extend(coords)
    elif kind == "GeometryCollection":
        for child in geometry.get("geometries", []):
            p, poly = _geometry_parts(child)
            points.extend(p)
            polygons.extend(poly)
    return points, polygons


def match_feature_to_regions(feature: dict, regions: list[dict]) -> list[str]:
    """Warnings match warning polygons; incidents match their reported point.

    If an event lacks the geometry appropriate to its feedType, use available
    geometry as a fallback. A missing geometry never causes a statewide guess.
    """
    props = feature.get("properties") or {}
    feed_type = str(props.get("feedType", "")).lower()
    points, event_polygons = _geometry_parts(feature.get("geometry"))
    matched: list[str] = []
    for region in regions:
        region_id = (region.get("properties") or {}).get("id")
        if not region_id:
            continue
        _, region_polygons = _geometry_parts(region.get("geometry"))
        hit = False
        if feed_type == "warning" and event_polygons:
            hit = any(_polygon_intersects(ep, rp) for ep in event_polygons for rp in region_polygons)
        elif feed_type == "incident" and points:
            hit = any(
                _point_in_polygon((float(p[0]), float(p[1])), rp)
                for p in points for rp in region_polygons
            )
        elif event_polygons:
            hit = any(_polygon_intersects(ep, rp) for ep in event_polygons for rp in region_polygons)
        elif points:
            hit = any(_point_in_polygon((float(p[0]), float(p[1])), rp) for p in points for rp in region_polygons)
        if hit:
            matched.append(str(region_id))
    return matched


def _plain_text(value: Any, limit: int = 120) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def format_event(feature: dict) -> str:
    props = feature.get("properties") or {}
    kind = str(props.get("feedType", "event")).capitalize()
    level = _plain_text(props.get("name") or props.get("category1"), 36)
    hazard = _plain_text(props.get("category2") or props.get("cap", {}).get("event"), 42)
    location = _plain_text(props.get("location"), 55)
    action = _plain_text(props.get("action"), 40)
    source_id = _plain_text(props.get("sourceId") or props.get("id"), 20)
    updated = _plain_text(props.get("updated") or props.get("created"), 24)
    parts = [f"VicEm {kind}: {level}"]
    if hazard:
        parts.append(hazard)
    if location:
        parts.append(location)
    if action:
        parts.append(f"Action: {action}")
#    if source_id:
#        parts.append(f"ID {source_id}")
#    if updated:
#        parts.append(updated)
    return " | ".join(parts)


class VicEmergencyService(BaseServicePlugin):
    config_section = "VicEmergency"
    name = "VicEmergency"
    description = "Route VicEmergency warnings and incidents for one configured MeshCore region to one alert channel"

    settings_schema = [
        {"key": "poll_interval_seconds", "label": "Poll interval", "type": "int", "min": 30, "default": DEFAULT_POLL_SECONDS, "unit": "s"},
        {"key": "feed_url", "label": "GeoJSON feed URL", "type": "str", "default": FEED_URL},
        {"key": "transmit_interval_seconds", "label": "Minimum time between transmissions", "type": "int", "min": 60, "default": 60, "unit": "s"},
        {"key": "alert_channel", "label": "Alert channel", "type": "str", "default": DEFAULT_ALERT_CHANNEL},
        {"key": "meshcore_region", "label": "MeshCore region ID", "type": "str", "default": DEFAULT_MESHCORE_REGION},
    ]

    def __init__(self, bot: Any):
        super().__init__(bot)
        cfg = bot.config
        self.enabled = cfg.getboolean(self.config_section, "enabled", fallback=False)
        self.poll_interval = max(30, cfg.getint(self.config_section, "poll_interval_seconds", fallback=DEFAULT_POLL_SECONDS))
        self.tx_interval = max(60, cfg.getint(self.config_section, "transmit_interval_seconds", fallback=60))
        self.feed_url = cfg.get(self.config_section, "feed_url", fallback=FEED_URL).strip()
        self.alert_channel = cfg.get(self.config_section, "alert_channel", fallback=DEFAULT_ALERT_CHANNEL).strip()
        self.meshcore_region_id = cfg.get(
            self.config_section, "meshcore_region", fallback=DEFAULT_MESHCORE_REGION
        ).strip().lstrip("#")
        self.region_file = Path(__file__).with_name("meshcore_regions.geojson")
        self.regions: list[dict] = []
        self.region: dict | None = None
        self._task: asyncio.Task | None = None
        self._last_tx = 0.0
        self._session = requests.Session()
        self._init_db()

    def _init_db(self) -> None:
        with self.bot.db_manager.connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS vicemergency_sent (
                    event_key TEXT NOT NULL,
                    region_id TEXT NOT NULL,
                    sent_at TEXT NOT NULL,
                    PRIMARY KEY (event_key, region_id)
                )
            """)
            conn.commit()

    def _load_regions(self) -> None:
        with self.region_file.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if data.get("type") != "FeatureCollection" or not isinstance(data.get("features"), list):
            raise ValueError("meshcore_regions.geojson must be a GeoJSON FeatureCollection")
        self.regions = [
            feature for feature in data["features"]
            if (feature.get("properties") or {}).get("id") and feature.get("geometry")
        ]
        if not self.regions:
            raise ValueError("No region features with properties.id and geometry were found")
        selected = [
            feature for feature in self.regions
            if str((feature.get("properties") or {}).get("id", "")).lstrip("#") == self.meshcore_region_id
        ]
        if not selected:
            available = sorted(str((r.get("properties") or {}).get("id")) for r in self.regions)
            raise ValueError(
                f"Configured MeshCore region {self.meshcore_region_id!r} not found in "
                f"meshcore_regions.geojson. Available IDs: {', '.join(available)}"
            )
        if not self.alert_channel:
            raise ValueError("VicEmergency alert_channel must not be empty")
        self.region = selected[0]
        self.logger.info(
            "VicEmergency: loaded %d region polygons; operating only in %s, sending to %s",
            len(self.regions), self.meshcore_region_id, self.alert_channel
        )

    @staticmethod
    def _event_key(feature: dict) -> str:
        p = feature.get("properties") or {}
        identity = "|".join(str(p.get(k) or "") for k in ("feedType", "sourceOrg", "sourceId", "updated", "created", "status", "action"))
        if not identity.strip("|"):
            identity = json.dumps(feature, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()

    def _already_sent(self, event_key: str, region_id: str) -> bool:
        with self.bot.db_manager.connection() as conn:
            row = conn.execute(
                "SELECT 1 FROM vicemergency_sent WHERE event_key=? AND region_id=?",
                (event_key, region_id),
            ).fetchone()
        return row is not None

    def _record_sent(self, event_key: str, region_id: str) -> None:
        with self.bot.db_manager.connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO vicemergency_sent(event_key, region_id, sent_at) VALUES (?, ?, ?)",
                (event_key, region_id, datetime.now(timezone.utc).isoformat()),
            )
            conn.commit()

    def _fetch_events(self) -> list[dict]:
        response = self._session.get(self.feed_url, timeout=30, headers={"Accept": "application/geo+json, application/json"})
        response.raise_for_status()
        payload = response.json()
        if payload.get("type") != "FeatureCollection" or not isinstance(payload.get("features"), list):
            raise ValueError("VicEmergency response is not a GeoJSON FeatureCollection")
        return payload["features"]

    async def _send_one(self, channel: str, scope: str, message: str) -> bool:
        # Do not begin another RF transmission until at least 60 seconds have
        # elapsed since the previous attempt (including attempts with uncertain ACK).
        remaining = self.tx_interval - (time.monotonic() - self._last_tx)
        if self._last_tx and remaining > 0:
            self.logger.info("VicEmergency TX queue: waiting %.0f seconds before %s", remaining, channel)
            await asyncio.sleep(remaining)
        # Keep every alert to one RF message. The central sender automatically
        # splits oversized text into multiple transmissions; truncating to the
        # channel/scope byte budget here ensures the 60-second spacing applies
        # to every individual alert transmission.
        budget = self.bot.command_manager.channel_body_budget(channel=channel, scope=scope)
        body = message.encode("utf-8")[:budget].decode("utf-8", errors="ignore").rstrip()
        try:
            return bool(await self.bot.command_manager.send_channel_message(
                channel, body, skip_user_rate_limit=True, scope=scope
            ))
        finally:
            # Start the next one-minute wait after the send call has completed,
            # not when it was queued, so internal radio latency cannot shorten
            # the required gap between completed transmissions.
            self._last_tx = time.monotonic()

    async def _poll_once(self) -> None:
        features = await asyncio.to_thread(self._fetch_events)
        queued = 0
        for feature in features:
            props = feature.get("properties") or {}
            feed_type = str(props.get("feedType", "")).lower()
            if feed_type not in {"warning", "incident"}:
                continue
            # Only the configured MeshCore region is considered. No alerts are
            # routed to other regions even if the event overlaps their polygons.
            if self.region is None or self.meshcore_region_id not in match_feature_to_regions(feature, [self.region]):
                continue
            event_key = self._event_key(feature)
            if self._already_sent(event_key, self.meshcore_region_id):
                continue
            message = format_event(feature)
            ok = await self._send_one(self.alert_channel, self.meshcore_region_id, message)
            if ok:
                self._record_sent(event_key, self.meshcore_region_id)
                queued += 1
                self.logger.info(
                    "VicEmergency %s %s routed to %s (scope=%s)",
                    feed_type, props.get("sourceId") or props.get("id"),
                    self.alert_channel, self.meshcore_region_id
                )
            else:
                self.logger.warning(
                    "VicEmergency message to %s failed; it will be retried next poll",
                    self.alert_channel
                )
        self.logger.info("VicEmergency poll complete: %d new regional transmission(s)", queued)

    async def start(self) -> None:
        if not self.enabled:
            self.logger.info("VicEmergency service disabled")
            return
        self._load_regions()
        self._running = True
        # First poll immediately, then continue at the configured interval.
        self._task = asyncio.create_task(self.run_periodic(
            self._poll_once,
            lambda: float(self.poll_interval),
            "VicEmergency poll failed",
            error_delay=60,
        ))
        self.logger.info("VicEmergency relay started (region=%s, channel=%s, poll=%ss, TX spacing=%ss; channel-only)", self.meshcore_region_id, self.alert_channel, self.poll_interval, self.tx_interval)

    async def stop(self) -> None:
        self._running = False
        await self._cancel_tasks(self._task)
        self._task = None
        self._session.close()
        self.logger.info("VicEmergency regional relay stopped")
