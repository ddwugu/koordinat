#!/usr/bin/env python3
import streamlit as st
from io import StringIO, BytesIO
from pathlib import Path
import csv
import re
import zipfile
import math
import datetime

# ============================================================
# CONFIG DEFAULT
# ============================================================

COORDINATE_SYSTEM = "AUTO"  # AUTO / TM3 / UTM / LATLON

TM3_AUTO_TRY_MERIDIANS = True
TM3_MERIDIANS = [
    103.5,  # Jambi 48.2 (utama)
    104.0,
    101.0,
    107.0,
    110.0,
]
TM3_CENTRAL_MERIDIAN = 103.5  # TM3 Jambi (DGN95/CDN96)

DEFAULT_UTM_ZONE = 48
DEFAULT_UTM_HEMISPHERE = "S"

AUTO_CLOSE_POLYGON = True
ALTITUDE_DEFAULT = 0

LINE_WIDTH = 3

# ============================================================
# HELPER: COORDINATE DETECTION + CONVERSION
# ============================================================

def tm3_to_latlon(easting, northing, central_meridian=TM3_CENTRAL_MERIDIAN):
    """
    TM-3 Indonesia (DGN95/CDN96 ≈ WGS84), false easting 200 000, false northing 1 500 000
    """
    a = 6378137.0
    f = 1 / 298.257223563
    e_sq = 2 * f - f * f
    e = math.sqrt(e_sq)

    k0 = 0.9999
    false_easting = 200000.0
    false_northing = 1500000.0

    x = easting - false_easting
    y = northing - false_northing

    M = y / k0
    mu = M / (a * (1 - e_sq/4 - 3*e_sq*e_sq/64 - 5*e_sq*e_sq*e_sq/256))

    e1 = (1 - math.sqrt(1 - e_sq)) / (1 + math.sqrt(1 - e_sq))

    phi1 = (mu +
            (3*e1/2 - 27*e1**3/32) * math.sin(2*mu) +
            (21*e1**2/16 - 55*e1**4/32) * math.sin(4*mu) +
            (151*e1**3/96) * math.sin(6*mu) +
            (1097*e1**4/512) * math.sin(8*mu))

    C1 = e_sq * math.cos(phi1)**2 / (1 - e_sq)
    T1 = math.tan(phi1)**2
    N1 = a / math.sqrt(1 - e_sq * math.sin(phi1)**2)
    R1 = a * (1 - e_sq) / (1 - e_sq * math.sin(phi1)**2)**1.5
    D = x / (N1 * k0)

    lat = phi1 - (N1 * math.tan(phi1) / R1) * (
        D**2/2 -
        (5 + 3*T1 + 10*C1 - 4*C1**2 - 9*e_sq) * D**4/24 +
        (61 + 90*T1 + 298*C1 + 45*T1**2 - 252*e_sq - 3*C1**2) * D**6/720
    )

    lon = (D -
           (1 + 2*T1 + C1) * D**3/6 +
           (5 - 2*C1 + 28*T1 - 3*C1**2 + 8*e_sq + 24*T1**2) * D**5/120) / math.cos(phi1)

    lat = math.degrees(lat)
    lon = central_meridian + math.degrees(lon)
    return lat, lon


def utm_to_latlon(easting, northing, zone_number, hemisphere="S",
                  auto_fix_northing=True):
    """
    UTM → lat/lon, WGS84
    """
    if hemisphere == "S" and northing < 5000000 and auto_fix_northing:
        northing += 10000000.0

    a = 6378137.0
    e = 0.081819191
    e_sq = e * e
    k0 = 0.9996

    x = easting - 500000.0
    if hemisphere == "S":
        y = northing - 10000000.0
    else:
        y = northing

    lon_origin = (zone_number - 1) * 6 - 180 + 3

    M = y / k0
    mu = M / (a * (1 - e_sq/4 - 3*e_sq*e_sq/64 - 5*e_sq*e_sq*e_sq/256))

    e1 = (1 - math.sqrt(1 - e_sq)) / (1 + math.sqrt(1 - e_sq))

    phi1 = (mu +
            (3*e1/2 - 27*e1**3/32) * math.sin(2*mu) +
            (21*e1**2/16 - 55*e1**4/32) * math.sin(4*mu) +
            (151*e1**3/96) * math.sin(6*mu))

    C1 = e_sq * math.cos(phi1)**2 / (1 - e_sq)
    T1 = math.tan(phi1)**2
    N1 = a / math.sqrt(1 - e_sq * math.sin(phi1)**2)
    R1 = a * (1 - e_sq) / (1 - e_sq * math.sin(phi1)**2)**1.5
    D = x / (N1 * k0)

    lat = phi1 - (N1 * math.tan(phi1) / R1) * (
        D**2/2 -
        (5 + 3*T1 + 10*C1 - 4*C1**2 - 9*e_sq) * D**4/24 +
        (61 + 90*T1 + 298*C1 + 45*T1**2 - 252*e_sq - 3*C1**2) * D**6/720
    )
    lon = (D -
           (1 + 2*T1 + C1) * D**3/6 +
           (5 - 2*C1 + 28*T1 - 3*C1**2 + 8*e_sq + 24*T1**2) * D**5/120) / math.cos(phi1)

    lat = math.degrees(lat)
    lon = lon_origin + math.degrees(lon)
    return lat, lon


def is_valid_indonesia_coordinate(lat, lon):
    return (-11 <= lat <= 6) and (95 <= lon <= 141)


def try_tm3_meridians(x, y, meridians, target_area="Jambi"):
    results = []
    for meridian in meridians:
        try:
            lat, lon = tm3_to_latlon(x, y, meridian)
            if is_valid_indonesia_coordinate(lat, lon):
                if target_area == "Jambi":
                    t_lat, t_lon = -1.6, 103.6
                else:
                    t_lat, t_lon = 0.0, 110.0
                dist = ((lat - t_lat) ** 2 + (lon - t_lon) ** 2) ** 0.5
                results.append((lat, lon, meridian, dist))
        except Exception:
            continue

    if results:
        results.sort(key=lambda r: r[3])
        return results[0][0], results[0][1], results[0][2]
    return None, None, None


def is_likely_tm3(x, y):
    try:
        xv = float(x)
        yv = float(y)
        if 0 <= xv <= 600000 and 0 <= yv <= 4500000:
            if 100000 <= xv <= 300000 and 1000000 <= yv <= 2000000:
                return True
        return False
    except Exception:
        return False


def is_likely_utm(x, y):
    try:
        xv = float(x)
        yv = float(y)
        return (100000 <= abs(xv) <= 900000) and (0 <= abs(yv) <= 10000000)
    except Exception:
        return False


def is_likely_latlon(x, y):
    try:
        xv = float(x)
        yv = float(y)
        return (-180 <= xv <= 180) and (-90 <= yv <= 90)
    except Exception:
        return False


# ============================================================
# PARSER: DMS / DECIMAL
# ============================================================

def _dms_to_decimal(dms_str):
    """
    Parser DMS super longgar:
    - Terima format seperti: 103° 36' 07.796" atau 103 36 07.796
    - Tanda minus di depan / huruf S/W di belakang dipakai sebagai sign.
    """
    s = str(dms_str).strip()
    if not s:
        return None

    # detect sign
    sign = 1
    if re.search(r'^[\-\u2212]', s):  # minus atau minus unicode
        sign = -1
    if re.search(r'[SsWw]\s*$', s):
        sign = -1

    # ambil semua angka (boleh ada koma / titik)
    nums = re.findall(r"\d+(?:[.,]\d+)?", s)
    if len(nums) == 0:
        return None

    # helper convert
    def _num(v):
        return float(v.replace(",", "."))

    if len(nums) >= 3:
        d = _num(nums[0])
        m = _num(nums[1])
        sec = _num(nums[2])
        return sign * (d + m/60.0 + sec/3600.0)
    elif len(nums) == 2:
        d = _num(nums[0])
        m = _num(nums[1])
        return sign * (d + m/60.0)
    elif len(nums) == 1:
        # kalau cuma satu angka & masih ada simbol derajat/menit/detik,
        # asumsikan itu derajat saja
        if any(ch in s for ch in ["°", "º", "˚", "'", "′", '"']):
            return sign * _num(nums[0])
        return None


def _to_float_loose_multi(value):
    # coba dulu DMS
    dms_value = _dms_to_decimal(str(value))
    if dms_value is not None:
        return dms_value

    # fallback decimal biasa
    s = re.sub(r"[^0-9,.-]+", "", str(value)).strip()
    if not s:
        raise ValueError("empty numeric string")

    has_comma = "," in s
    has_dot = "." in s

    if has_comma and has_dot:
        lc, ld = s.rfind(","), s.rfind(".")
        dec = "," if lc > ld else "."
        thou = "." if dec == "," else ","
        s = s.replace(thou, "").replace(dec, ".")
    elif has_dot and not has_comma:
        if s.count(".") > 1:
            parts = s.split(".")
            s = parts[0] + "." + "".join(parts[1:])
    elif has_comma and not has_dot:
        if s.count(",") > 1:
            parts = s.split(",")
            s = parts[0] + "." + "".join(parts[1:])
        else:
            s = s.replace(",", ".")

    val = float(s)
    return val


# ============================================================
# CSV READER (DARI streamlit UploadedFile)
# ============================================================

def _normalize_header(header_text):
    s = header_text.replace("\ufeff", "")
    s = s.replace("\u200b", "")
    s = s.replace("\xa0", " ")
    return s.strip()


def detect_delimiter(sample):
    try:
        sniff = csv.Sniffer().sniff(sample, delimiters=[",", ";", "\t", "|"])
        return sniff.delimiter
    except Exception:
        return ","


def read_points_from_uploaded_csv(
    uploaded_file,
    coord_mode="AUTO",
    utm_zone=DEFAULT_UTM_ZONE,
    utm_hemisphere=DEFAULT_UTM_HEMISPHERE,
):
    text = uploaded_file.getvalue().decode("utf-8", errors="ignore")
    sio = StringIO(text)

    # detect delimiter
    sample = sio.read(4096)
    delim = detect_delimiter(sample)
    sio.seek(0)

    reader = csv.reader(sio, delimiter=delim)
    header = next(reader, None)
    if header is None:
        raise ValueError("Empty CSV")

    norm = [_normalize_header(h) for h in header]
    lower = [h.lower() for h in norm]

    # find X/Y
    ix = None
    iy = None
    for nm in ["x", "longitude", "lon", "lng", "long", "easting", "bujur"]:
        if nm in lower:
            ix = lower.index(nm)
            break
    for nm in ["y", "latitude", "lat", "northing", "lintang"]:
        if nm in lower:
            iy = lower.index(nm)
            break

    if ix is None or iy is None:
        raise ValueError(f"Cannot find X/Y columns in header: {norm}")

    # first data row for detection
    first_row = None
    for row in reader:
        if row and not all(c.strip() == "" for c in row):
            first_row = row
            break

    coord_system_detected = None
    if first_row and len(first_row) > max(ix, iy):
        x_sample = _to_float_loose_multi(first_row[ix])
        y_sample = _to_float_loose_multi(first_row[iy])

        if coord_mode == "AUTO":
            if is_likely_tm3(x_sample, y_sample):
                coord_system_detected = "TM3"
            elif is_likely_utm(x_sample, y_sample):
                coord_system_detected = "UTM"
            elif is_likely_latlon(x_sample, y_sample):
                coord_system_detected = "LatLon"
            else:
                coord_system_detected = "LatLon"
        else:
            coord_system_detected = coord_mode
    else:
        coord_system_detected = "LatLon"

    # reset reader
    sio.seek(0)
    reader = csv.reader(sio, delimiter=delim)
    next(reader)

    pts = []
    active_meridian = None
    row_count = 0

    for row in reader:
        if not row or all(c.strip() == "" for c in row):
            continue
        if len(row) <= max(ix, iy):
            continue

        try:
            x = _to_float_loose_multi(row[ix])
            y = _to_float_loose_multi(row[iy])

            if coord_system_detected == "TM3":
                if TM3_AUTO_TRY_MERIDIANS and row_count == 0:
                    lat, lon, best_meridian = try_tm3_meridians(
                        x, y, TM3_MERIDIANS, "Jambi"
                    )
                    if best_meridian is None:
                        active_meridian = TM3_CENTRAL_MERIDIAN
                        lat, lon = tm3_to_latlon(x, y, active_meridian)
                    else:
                        active_meridian = best_meridian
                else:
                    if active_meridian is None:
                        active_meridian = TM3_CENTRAL_MERIDIAN
                    lat, lon = tm3_to_latlon(x, y, active_meridian)

            elif coord_system_detected == "UTM":
                lat, lon = utm_to_latlon(
                    x,
                    y,
                    utm_zone,
                    utm_hemisphere,
                    auto_fix_northing=True,
                )
            else:
                lon, lat = x, y

            pts.append((lon, lat))
            row_count += 1
        except Exception:
            continue

    return pts, coord_system_detected


# ============================================================
# KML / KMZ BUILDER – warna beda + label centroid
# ============================================================

LINE_COLOR_PALETTE = [
    "ff0000ff",
    "ff00ff00",
    "ffff0000",
    "ff00ffff",
    "ffff00ff",
    "ffffff00",
    "ff8080ff",
    "ff80ff80",
    "ffff8080",
]

POLY_COLOR_PALETTE = [
    "7f0000ff",
    "7f00ff00",
    "7fffff00",
    "7f00ffff",
    "7ffff0ff",
    "7fffff00",
    "7f8080ff",
    "7f80ff80",
    "7ffff080",
]


def ensure_closed(coords, auto_close=True):
    if not coords:
        return coords
    if auto_close and coords[0] != coords[-1]:
        return coords + [coords[0]]
    return coords


def kml_header_base(doc_name, doc_desc):
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <name>{doc_name}</name>
    <description>{doc_desc}</description>
    <open>1</open>
"""


def kml_style(style_id, line_color, line_width, poly_color, label_scale=1.0):
    return f"""    <Style id="{style_id}">
      <LineStyle>
        <color>{line_color}</color>
        <width>{line_width}</width>
      </LineStyle>
      <PolyStyle>
        <color>{poly_color}</color>
      </PolyStyle>
      <IconStyle>
        <scale>0.0</scale>
      </IconStyle>
      <LabelStyle>
        <scale>{label_scale}</scale>
      </LabelStyle>
    </Style>
"""


def kml_polygon_placemark(name, coords, altitude=0, style_url="#polyStyle"):
    coord_str = " ".join(f"{lon},{lat},{altitude}" for lon, lat in coords)
    return f"""    <Placemark>
      <name>{name}</name>
      <styleUrl>{style_url}</styleUrl>
      <Polygon>
        <extrude>0</extrude>
        <altitudeMode>clampToGround</altitudeMode>
        <outerBoundaryIs>
          <LinearRing>
            <coordinates>
              {coord_str}
            </coordinates>
          </LinearRing>
        </outerBoundaryIs>
      </Polygon>
    </Placemark>
"""


def kml_label_placemark(name, lon, lat, altitude=0, style_url="#polyStyle"):
    return f"""    <Placemark>
      <name>{name}</name>
      <styleUrl>{style_url}</styleUrl>
      <Point>
        <coordinates>{lon},{lat},{altitude}</coordinates>
      </Point>
    </Placemark>
"""


def kml_footer():
    return "  </Document>\n</kml>\n"


def polygon_centroid(coords):
    if not coords:
        return 0.0, 0.0

    pts = coords[:-1] if len(coords) > 1 and coords[0] == coords[-1] else coords

    if len(pts) == 1:
        return pts[0]

    A = 0.0
    Cx = 0.0
    Cy = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        cross = x1 * y2 - x2 * y1
        A += cross
        Cx += (x1 + x2) * cross
        Cy += (y1 + y2) * cross

    A *= 0.5
    if abs(A) < 1e-12:
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return sum(xs) / len(xs), sum(ys) / len(ys)

    Cx /= (6.0 * A)
    Cy /= (6.0 * A)
    return Cx, Cy


def build_kml_kmz_multi(polygons, altitude=0, doc_title="Batch Polygons"):
    doc_desc = f"Generated on {datetime.datetime.now().isoformat()}"
    parts = [kml_header_base(doc_title, doc_desc)]

    style_ids = []
    for i, _poly in enumerate(polygons):
        style_id = f"polyStyle{i}"
        line_color = LINE_COLOR_PALETTE[i % len(LINE_COLOR_PALETTE)]
        poly_color = POLY_COLOR_PALETTE[i % len(POLY_COLOR_PALETTE)]
        parts.append(
            kml_style(style_id, line_color, LINE_WIDTH, poly_color, label_scale=0.7)
        )
        style_ids.append(style_id)

    for (poly, style_id) in zip(polygons, style_ids):
        pts = ensure_closed(poly["points"], auto_close=AUTO_CLOSE_POLYGON)

        parts.append(
            kml_polygon_placemark(
                poly["name"], pts, altitude=altitude, style_url=f"#{style_id}"
            )
        )

        cx, cy = polygon_centroid(pts)
        parts.append(
            kml_label_placemark(
                poly["name"], cx, cy, altitude=altitude, style_url=f"#{style_id}"
            )
        )

    parts.append(kml_footer())
    kml_text = "".join(parts)
    kml_bytes = kml_text.encode("utf-8")

    kmz_buf = BytesIO()
    with zipfile.ZipFile(kmz_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{doc_title}.kml", kml_text)
    kmz_buf.seek(0)
    kmz_bytes = kmz_buf.read()

    return kml_bytes, kmz_bytes


# ============================================================
# STREAMLIT APP
# ============================================================

def main():
    st.set_page_config(page_title="CSV to KML/KMZ Converter", layout="centered")

    st.title("CSV → KML/KMZ Converter")
    st.caption("Support: DMS, Decimal Lat/Lon, UTM, TM-3 Jambi (DGN95/CDN96).")

    uploaded_files = st.file_uploader(
        "Upload satu atau banyak CSV koordinat",
        type=["csv"],
        accept_multiple_files=True,
    )

    with st.expander("Advanced options", expanded=False):
        coord_mode = st.selectbox(
            "Coordinate system mode",
            options=["AUTO", "TM3", "UTM", "LATLON"],
            index=0,
            help="AUTO akan deteksi TM-3 / UTM / LatLon dari nilai X/Y.",
        )
        utm_zone = st.number_input(
            "UTM zone (for UTM mode)",
            min_value=1,
            max_value=60,
            value=DEFAULT_UTM_ZONE,
        )
        utm_hemi = st.selectbox(
            "UTM hemisphere",
            options=["N", "S"],
            index=1 if DEFAULT_UTM_HEMISPHERE == "S" else 0,
        )
        altitude = st.number_input(
            "Altitude (m, for KML polygons)",
            value=ALTITUDE_DEFAULT,
            step=1,
        )

    if uploaded_files:
        st.write("Total files:", len(uploaded_files))
        st.write(", ".join(f.name for f in uploaded_files))

        if st.button("Convert ALL to single KML/KMZ"):
            polys = []
            summary_rows = []

            for uf in uploaded_files:
                try:
                    pts, detected = read_points_from_uploaded_csv(
                        uf,
                        coord_mode=coord_mode,
                        utm_zone=int(utm_zone),
                        utm_hemisphere=utm_hemi,
                    )
                    if len(pts) < 3:
                        summary_rows.append(
                            {
                                "file": uf.name,
                                "points": len(pts),
                                "coord_system": detected,
                                "status": "SKIPPED (<3 points)",
                            }
                        )
                        continue

                    polys.append({"name": Path(uf.name).stem, "points": pts})
                    summary_rows.append(
                        {
                            "file": uf.name,
                            "points": len(pts),
                            "coord_system": detected,
                            "status": "OK",
                        }
                    )
                except Exception as e:
                    summary_rows.append(
                        {
                            "file": uf.name,
                            "points": 0,
                            "coord_system": "-",
                            "status": f"ERROR: {e}",
                        }
                    )

            if not polys:
                st.error("Tidak ada file valid (butuh ≥3 titik per file).")
                if summary_rows:
                    st.subheader("Summary")
                    st.table(summary_rows)
                return

            st.success(f"Berhasil parse {len(polys)} polygon dari {len(uploaded_files)} file.")

            st.subheader("Summary per file")
            st.table(summary_rows)

            first_poly = polys[0]
            sample = first_poly["points"][:5]
            st.subheader(f"Sample coordinates (file: {first_poly['name']})")
            st.table({"lon": [p[0] for p in sample], "lat": [p[1] for p in sample]})

            doc_title = "batch_polygons"
            kml_bytes, kmz_bytes = build_kml_kmz_multi(
                polys, altitude=altitude, doc_title=doc_title
            )

            st.subheader("Download results (all polygons combined)")
            st.download_button(
                label="Download KML (all polygons)",
                data=kml_bytes,
                file_name=f"{doc_title}.kml",
                mime="application/vnd.google-earth.kml+xml",
            )
            st.download_button(
                label="Download KMZ (all polygons)",
                data=kmz_bytes,
                file_name=f"{doc_title}.kmz",
                mime="application/vnd.google-earth.kml+xml",
            )


if __name__ == "__main__":
    main()
