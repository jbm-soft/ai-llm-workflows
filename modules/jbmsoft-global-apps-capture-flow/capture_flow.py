import os
import re
import subprocess
import time
import xml.etree.ElementTree as ET

OUT_DIR = r"C:\Users\jaewon\.gemini\antigravity\brain\3175b583-ffef-41b3-877a-5eb399ed3cc5\drivemaster_screenshots"
os.makedirs(OUT_DIR, exist_ok=True)


def adb(*args: str, check: bool = False) -> str:
    res = subprocess.run(["adb", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and res.returncode != 0:
        raise RuntimeError(f"adb {args} failed: {res.stderr}")
    return res.stdout


def cap(name: str, wait: float = 0.9) -> str:
    time.sleep(wait)
    remote = "/sdcard/_dm_cap.png"
    local = os.path.join(OUT_DIR, name)
    adb("shell", "screencap", "-p", remote)
    adb("pull", remote, local)
    print(f"CAPTURED: {name} ({os.path.getsize(local)} bytes)")
    return local


def dump_nodes() -> list[tuple[str, tuple[int, int, int, int]]]:
    adb("shell", "uiautomator", "dump", "/sdcard/_dm_ui.xml")
    xml_text = adb("shell", "cat", "/sdcard/_dm_ui.xml")
    nodes = []
    try:
        root = ET.fromstring(xml_text[xml_text.find("<?xml"):])
        for n in root.iter("node"):
            desc = (n.attrib.get("content-desc") or n.attrib.get("text") or "").strip()
            b = n.attrib.get("bounds", "")
            m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", b)
            if m:
                coords = tuple(int(x) for x in m.groups())
                nodes.append((desc, coords))
    except Exception as e:
        print("XML parse warn:", e)
    return nodes


def tap_center(coords: tuple[int, int, int, int], wait: float = 0.8) -> None:
    x = (coords[0] + coords[2]) // 2
    y = (coords[1] + coords[3]) // 2
    adb("shell", "input", "tap", str(x), str(y))
    time.sleep(wait)


def find_and_tap(substr: str, wait: float = 0.9, exact: bool = False) -> bool:
    for desc, coords in dump_nodes():
        if (exact and desc == substr) or (not exact and substr.lower() in desc.lower()):
            print(f"TAP '{substr}' -> '{desc[:40]}' {coords}")
            tap_center(coords, wait=wait)
            return True
    print(f"WARN: '{substr}' not found")
    return False


def main() -> None:
    # Already running past splash
    cap("01_onboarding_step1.png", wait=1.5)

    # Next -> Step 2 -> Next -> Step 3
    find_and_tap("Next", wait=0.9)
    find_and_tap("Next", wait=1.0)
    cap("02_onboarding_step3.png", wait=0.7)

    # Get Started -> Paywall
    find_and_tap("Get Started", wait=1.1)
    cap("03_paywall.png", wait=0.8)

    # Dismiss paywall to Home Hub (Bus)
    if not find_and_tap("Continue with 3 Free Courses", wait=1.0):
        adb("shell", "input", "keyevent", "4")
        time.sleep(0.9)
    cap("04_hub_bus.png", wait=0.8)

    # Switch to Settings first to switch app to KOREAN so core screens showcase KR flagship + later JA!
    find_and_tap("Pro & Settings", wait=0.9)
    time.sleep(0.4)
    # Scroll slightly if needed or tap 한국어 pill directly
    if not find_and_tap("한국어", wait=1.0):
        adb("shell", "input", "swipe", "540", "1300", "540", "600", "300")
        time.sleep(0.5)
        find_and_tap("한국어", wait=1.0)

    # Go back to Hub (Korean!)
    find_and_tap("코스 연습", wait=0.9)
    cap("04_hub_bus_ko.png", wait=0.8)

    # Moto tab
    find_and_tap("2종소형", wait=0.8)
    cap("05_hub_moto.png", wait=0.7)

    # Trailer tab
    find_and_tap("트레일러", wait=0.8)
    cap("06_hub_trailer.png", wait=0.7)

    # Back to Large Bus -> open bus_crank Guided Formula Simulator
    find_and_tap("대형버스", wait=0.8)
    find_and_tap("굴절코스", wait=0.9)
    find_and_tap("공식 튜토리얼", wait=1.4)
    # Tap 우끝 quick steer button & hold GAS for 2.2s so bus moves forward turning with tire trail!
    find_and_tap("우끝", wait=0.3)
    # Hold GAS pedal (bottom-right area of 1080x1920)
    adb("shell", "input", "swipe", "935", "1740", "935", "1740", "1800")
    cap("07_sim_bus_crank.png", wait=0.5)

    # Exit simulator back to Hub
    adb("shell", "input", "keyevent", "4")
    time.sleep(0.9)

    # Open Moto Crank Simulator
    find_and_tap("2종소형", wait=0.8)
    find_and_tap("굴절코스", wait=0.9)
    find_and_tap("공식 튜토리얼", wait=1.4)
    # Press GAS briefly to move onto crank showing balance bar + moto sprite
    adb("shell", "input", "swipe", "935", "1740", "935", "1740", "900")
    cap("08_sim_moto_crank.png", wait=0.5)

    # Exit simulator back to Hub
    adb("shell", "input", "keyevent", "4")
    time.sleep(0.9)

    # Handbook Blueprints tab
    find_and_tap("공식 도감", wait=0.9)
    cap("09_handbook_blueprints.png", wait=0.8)

    # Records & Certificate tab
    find_and_tap("합격 기록", wait=0.9)
    cap("10_records_certificate.png", wait=0.8)

    # Settings & Cross-promo tab (scroll down slightly to reveal JBMSOFT Collection too)
    find_and_tap("프로 · 설정", wait=0.9)
    cap("11_settings_crosspromo.png", wait=0.8)

    # Switch live to JAPANESE (日本語) and open Course Hub!
    find_and_tap("日本語", wait=1.0)
    find_and_tap("コース", wait=0.9)
    cap("12_global_ja_hub.png", wait=0.8)

    # Check logcat errors
    logs = adb("logcat", "-d", "*:E")
    interesting = [
        ln for ln in logs.splitlines()
        if any(k in ln for k in ("FATAL", "AndroidRuntime", "flutter", "RenderFlex", "drivemaster", "EXCEPTION"))
    ]
    print(f"LOGCAT_ISSUES_COUNT={len(interesting)}")
    for ln in interesting[:30]:
        print("LOG:", ln)


if __name__ == "__main__":
    main()
