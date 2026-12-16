#!/usr/bin/env python3
"""
Fetch Dutch military sites (kazernes, vliegbases, etc.) from OpenStreetMap
via the Overpass API and output compact JSON files for KazNav.
"""

import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

OVERPASS_MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]

OUTPUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
LOCATIES_DIR = os.path.join(OUTPUT_DIR, "locaties")
INDEX_FILE = os.path.join(OUTPUT_DIR, "index.json")

USER_AGENT = "KazNav/1.0 (https://github.com/KazNav; open-source OSM navigator)"


def slugify(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[àáâãäå]", "a", text)
    text = re.sub(r"[èéêë]", "e", text)
    text = re.sub(r"[ìíîï]", "i", text)
    text = re.sub(r"[òóôõö]", "o", text)
    text = re.sub(r"[ùúûü]", "u", text)
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "locatie"


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def round_coord(val: float, decimals: int = 5) -> float:
    return round(val, decimals)


CURRENT_MIRROR_IDX = 0


def overpass_query(query: str, max_retries: int = 5, timeout: int = 45) -> dict:
    """Execute an Overpass QL query with exponential backoff and sticky mirror fallback."""
    global CURRENT_MIRROR_IDX
    data = urllib.parse.urlencode({"data": query}).encode("utf-8")
    last_err = None

    for attempt in range(max_retries):
        idx = (CURRENT_MIRROR_IDX + attempt) % len(OVERPASS_MIRRORS)
        mirror = OVERPASS_MIRRORS[idx]
        req = urllib.request.Request(
            mirror,
            data=data,
            headers={"User-Agent": USER_AGENT, "Content-Type": "application/x-www-form-urlencoded"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                CURRENT_MIRROR_IDX = idx
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last_err = e
            wait = min(2 ** attempt, 16)
            print(f"  [!] Overpass error on {mirror} (attempt {attempt + 1}/{max_retries}): {e}. Waiting {wait}s...", file=sys.stderr)
            time.sleep(wait)

    raise RuntimeError(f"All Overpass mirrors failed after {max_retries} attempts: {last_err}")


def point_in_polygon(lat: float, lon: float, poly: list) -> bool:
    """Ray-casting algorithm for point-in-polygon."""
    if not poly or len(poly) < 3:
        return False
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        yi, xi = poly[i][0], poly[i][1]
        yj, xj = poly[j][0], poly[j][1]
        if ((yi > lat) != (yj > lat)) and (lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def polygon_centroid(poly: list) -> tuple[float, float]:
    if not poly:
        return 0.0, 0.0
    lat = sum(p[0] for p in poly) / len(poly)
    lon = sum(p[1] for p in poly) / len(poly)
    return round_coord(lat), round_coord(lon)


def extract_outer_polygon(element: dict) -> list:
    """Extract outer polygon coordinates [[lat, lon], ...] from a way or relation with geometry."""
    etype = element.get("type")
    if etype == "way":
        geom = element.get("geometry", [])
        return [[round_coord(pt["lat"]), round_coord(pt["lon"])] for pt in geom]
    elif etype == "relation":
        members = element.get("members", [])
        outer_ways = [m.get("geometry", []) for m in members if m.get("role") == "outer" and m.get("geometry")]
        if not outer_ways:
            outer_ways = [m.get("geometry", []) for m in members if m.get("geometry")]
        if not outer_ways:
            return []
        # Stitch outer ways if possible, or pick the largest ring
        rings = []
        current = []
        for w in outer_ways:
            pts = [[round_coord(pt["lat"]), round_coord(pt["lon"])] for pt in w]
            if not pts:
                continue
            if not current:
                current = pts
            elif current[-1] == pts[0]:
                current.extend(pts[1:])
            elif current[-1] == pts[-1]:
                current.extend(reversed(pts[:-1]))
            else:
                rings.append(current)
                current = pts
        if current:
            rings.append(current)
        return max(rings, key=len) if rings else []
    return []


def fetch_military_sites() -> list:
    """Fetch all named military sites in the Netherlands."""
    print("1. Ophalen van Nederlandse defensielocaties via Overpass API...")
    query = """
    [out:json][timeout:90];
    area["ISO3166-1"="NL"][admin_level=2]->.nl;
    (
      way["landuse"="military"]["name"](area.nl);
      relation["landuse"="military"]["name"](area.nl);
      way["military"~"^(barracks|airfield|naval_base|base|training_area)$"]["name"](area.nl);
      relation["military"~"^(barracks|airfield|naval_base|base|training_area)$"]["name"](area.nl);
    );
    out geom;
    """
    res = overpass_query(query, timeout=90)
    elements = res.get("elements", [])
    print(f"   Gevonden ruwe elementen: {len(elements)}")

    sites_by_slug = {}
    for el in elements:
        tags = el.get("tags", {})
        name = tags.get("name", "").strip()
        if not name:
            continue
        poly = extract_outer_polygon(el)
        if len(poly) < 3:
            continue

        slug = slugify(name)
        # Prefer relations or larger polygons if duplicate name exists
        if slug in sites_by_slug:
            if len(poly) <= len(sites_by_slug[slug]["poly"]):
                continue

        lats = [p[0] for p in poly]
        lons = [p[1] for p in poly]
        sites_by_slug[slug] = {
            "osm_id": f"{el['type']}/{el['id']}",
            "name": name,
            "slug": slug,
            "military_type": tags.get("military") or tags.get("landuse", "military"),
            "poly": poly,
            "bbox": [min(lats), min(lons), max(lats), max(lons)],
        }

    sites = sorted(sites_by_slug.values(), key=lambda s: s["name"])
    print(f"   Unieke benoemde defensielocaties: {len(sites)}")
    return sites


def fetch_site_details(site: dict) -> dict:
    """Fetch buildings, gates, and road network for a single site."""
    s, w, n, e = site["bbox"]
    pad = 0.0015  # ~150m padding around site for gates and connecting roads
    bbox_str = f"{s - pad:.5f},{w - pad:.5f},{n + pad:.5f},{e + pad:.5f}"

    query = f"""
    [out:json][timeout:60];
    (
      way["building"]({bbox_str});
      relation["building"]({bbox_str});
      node["addr:housenumber"]({bbox_str});
      node["barrier"~"^(gate|lift_gate)$"]({bbox_str});
      node["entrance"~"^(main|yes)$"]({bbox_str});
      way["highway"]["highway"!~"^(proposed|construction)$"]({bbox_str});
    );
    out body;
    >;
    out skel qt;
    """
    res = overpass_query(query, timeout=90)
    elements = res.get("elements", [])

    nodes_map = {}
    ways = []
    relations = []
    gate_nodes = []
    addr_nodes = []
    cities = []

    for el in elements:
        etype = el.get("type")
        if etype == "node":
            nodes_map[el["id"]] = (round_coord(el["lat"]), round_coord(el["lon"]))
            tags = el.get("tags", {})
            if tags.get("barrier") in ("gate", "lift_gate") or tags.get("entrance") in ("main", "yes"):
                gate_nodes.append({
                    "id": el["id"],
                    "lat": round_coord(el["lat"]),
                    "lon": round_coord(el["lon"]),
                    "name": tags.get("name") or ("Hoofdingang" if tags.get("entrance") == "main" else "Poort"),
                    "type": tags.get("barrier") or tags.get("entrance", "gate"),
                })
            if tags.get("addr:housenumber") or tags.get("ref"):
                addr_nodes.append({
                    "lat": round_coord(el["lat"]),
                    "lon": round_coord(el["lon"]),
                    "housenumber": tags.get("addr:housenumber", "").strip(),
                    "street": tags.get("addr:street", "").strip(),
                    "ref": tags.get("ref", "").strip(),
                })
            if tags.get("addr:city"):
                cities.append(tags.get("addr:city").strip())
        elif etype == "way":
            ways.append(el)
        elif etype == "relation":
            relations.append(el)

    site_poly = site["poly"]
    buildings = []
    road_nodes_used = {}
    road_node_list = []
    road_edges = []

    def get_road_node_idx(nid: int) -> int:
        if nid not in road_nodes_used:
            lat, lon = nodes_map[nid]
            road_nodes_used[nid] = len(road_node_list)
            road_node_list.append([lat, lon])
        return road_nodes_used[nid]

    highway_coords = []

    for way in ways:
        tags = way.get("tags", {})
        nds = way.get("nodes", [])
        coords = [list(nodes_map[nid]) for nid in nds if nid in nodes_map]
        if len(coords) < 2:
            continue

        if "building" in tags:
            clat, clon = polygon_centroid(coords)
            if point_in_polygon(clat, clon, site_poly):
                b_name = tags.get("name", "").strip()
                b_ref = tags.get("ref", "").strip()
                b_hnr = tags.get("addr:housenumber", "").strip()
                b_street = tags.get("addr:street", "").strip()
                b_desc = tags.get("description", "").strip()
                if not b_hnr or not b_ref:
                    for an in addr_nodes:
                        if point_in_polygon(an["lat"], an["lon"], coords):
                            if not b_hnr and an["housenumber"]:
                                b_hnr = an["housenumber"]
                            if not b_street and an["street"]:
                                b_street = an["street"]
                            if not b_ref and an["ref"]:
                                b_ref = an["ref"]
                            break
                buildings.append({
                    "id": f"w{way['id']}",
                    "name": b_name,
                    "ref": b_ref,
                    "housenumber": b_hnr,
                    "street": b_street,
                    "description": b_desc,
                    "lat": clat,
                    "lon": clon,
                    "poly": coords,
                })
        elif "highway" in tags:
            valid_nds = [nid for nid in nds if nid in nodes_map]
            for i in range(len(valid_nds) - 1):
                u_id, v_id = valid_nds[i], valid_nds[i + 1]
                u_idx = get_road_node_idx(u_id)
                v_idx = get_road_node_idx(v_id)
                u_pt, v_pt = road_node_list[u_idx], road_node_list[v_idx]
                dist = round(haversine_m(u_pt[0], u_pt[1], v_pt[0], v_pt[1]), 1)
                if dist > 0:
                    road_edges.append([u_idx, v_idx, dist])
                    highway_coords.append((u_pt, v_pt))

    ways_by_id = {w["id"]: w for w in ways}
    for rel in relations:
        tags = rel.get("tags", {})
        if "building" not in tags:
            continue
        outer_coords = []
        for m in rel.get("members", []):
            if m.get("type") == "way" and m.get("role", "outer") in ("outer", ""):
                w = ways_by_id.get(m.get("ref"))
                if w:
                    pts = [list(nodes_map[nid]) for nid in w.get("nodes", []) if nid in nodes_map]
                    if pts:
                        outer_coords.extend(pts)
        if len(outer_coords) < 3:
            continue
        clat, clon = polygon_centroid(outer_coords)
        if point_in_polygon(clat, clon, site_poly) or any(point_in_polygon(p[0], p[1], site_poly) for p in outer_coords):
            b_name = tags.get("name", "").strip()
            b_ref = tags.get("ref", "").strip()
            b_hnr = tags.get("addr:housenumber", "").strip()
            b_street = tags.get("addr:street", "").strip()
            b_desc = tags.get("description", "").strip()
            if not b_hnr or not b_ref:
                for an in addr_nodes:
                    if point_in_polygon(an["lat"], an["lon"], outer_coords):
                        if not b_hnr and an["housenumber"]:
                            b_hnr = an["housenumber"]
                        if not b_street and an["street"]:
                            b_street = an["street"]
                        if not b_ref and an["ref"]:
                            b_ref = an["ref"]
                        break
            buildings.append({
                "id": f"r{rel['id']}",
                "name": b_name,
                "ref": b_ref,
                "housenumber": b_hnr,
                "street": b_street,
                "description": b_desc,
                "lat": clat,
                "lon": clon,
                "poly": outer_coords,
            })

    # Filter gates to those inside or near the site polygon (~80m)
    # Using bbox + slight margin as fast pre-filter, or point-in-polygon
    gates = []
    for g in gate_nodes:
        if point_in_polygon(g["lat"], g["lon"], site_poly):
            gates.append(g)
        else:
            # Check if near any vertex of site_poly (within 100m)
            for pt in site_poly[::max(1, len(site_poly) // 40)]:
                if haversine_m(g["lat"], g["lon"], pt[0], pt[1]) < 100:
                    gates.append(g)
                    break

    # Fallback gate: find a road segment crossing the site boundary
    if not gates and highway_coords:
        for u_pt, v_pt in highway_coords:
            u_in = point_in_polygon(u_pt[0], u_pt[1], site_poly)
            v_in = point_in_polygon(v_pt[0], v_pt[1], site_poly)
            if u_in != v_in:
                mid_lat = round_coord((u_pt[0] + v_pt[0]) / 2)
                mid_lon = round_coord((u_pt[1] + v_pt[1]) / 2)
                gates.append({
                    "id": "fallback-1",
                    "lat": mid_lat,
                    "lon": mid_lon,
                    "name": "Toegangspunt (automatisch)",
                    "type": "fallback",
                })
                break

    # Second fallback: nearest road node to site centroid
    if not gates and road_node_list:
        clat, clon = polygon_centroid(site_poly)
        nearest = min(road_node_list, key=lambda pt: haversine_m(clat, clon, pt[0], pt[1]))
        gates.append({
            "id": "fallback-2",
            "lat": nearest[0],
            "lon": nearest[1],
            "name": "Toegangspunt (nabijgelegen weg)",
            "type": "fallback",
        })

    plaats = max(set(cities), key=cities.count) if cities else ""

    return {
        "name": site["name"],
        "slug": site["slug"],
        "plaats": plaats,
        "type": site["military_type"],
        "poly": site_poly,
        "gates": gates,
        "buildings": buildings,
        "roads": {
            "nodes": road_node_list,
            "edges": road_edges,
        },
    }


def build_index_from_existing():
    """Build data/index.json from existing data/locaties/*.json files."""
    index_items = []
    files = sorted(f for f in os.listdir(LOCATIES_DIR) if f.endswith(".json"))
    for fname in files:
        fpath = os.path.join(LOCATIES_DIR, fname)
        with open(fpath, "r", encoding="utf-8") as f:
            details = json.load(f)
        for b in details.get("buildings", []):
            index_items.append({
                "id": b["id"],
                "kazerne": details["name"],
                "slug": details["slug"],
                "plaats": details.get("plaats", ""),
                "gebouw_naam": b.get("name", ""),
                "ref": b.get("ref", ""),
                "huisnummer": b.get("housenumber", ""),
                "lat": b["lat"],
                "lon": b["lon"],
            })
    index_data = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_sites": len(files),
        "total_buildings": len(index_items),
        "items": index_items,
    }
    with open(INDEX_FILE, "w", encoding="utf-8") as f:
        json.dump(index_data, f, separators=(",", ":"), ensure_ascii=False)
    print(f"Index gebouwd: {len(files)} locaties en {len(index_items)} gebouwen in {INDEX_FILE}.")


def main():
    os.makedirs(LOCATIES_DIR, exist_ok=True)
    if "--build-index" in sys.argv:
        build_index_from_existing()
        return

    resume = "--resume" in sys.argv
    sites = fetch_military_sites()

    index_items = []
    processed = 0

    for i, site in enumerate(sites, 1):
        loc_path = os.path.join(LOCATIES_DIR, f"{site['slug']}.json")
        if resume and os.path.exists(loc_path):
            processed += 1
            continue

        print(f"[{i}/{len(sites)}] Verwerken: {site['name']}...")
        try:
            details = fetch_site_details(site)
        except Exception as e:
            print(f"  [!] Fout bij {site['name']}: {e}", file=sys.stderr)
            continue

        # Skip sites with 0 buildings to keep index clean, or keep all?
        # Keeping all sites with >= 1 building or >= 1 gate makes it useful
        if not details["buildings"] and not details["gates"]:
            print(f"  [-] Overgeslagen (geen gebouwen en geen poorten)")
            continue

        with open(loc_path, "w", encoding="utf-8") as f:
            json.dump(details, f, separators=(",", ":"), ensure_ascii=False)

        processed += 1
        time.sleep(0.2)  # Polite rate-limiting

    build_index_from_existing()


if __name__ == "__main__":
    main()
