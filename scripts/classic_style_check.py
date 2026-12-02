"""Compile installed classic style assignments with their actual Swift types."""
import re
import subprocess
import tempfile
from pathlib import Path


def installed_classic_gesture(tg: Path, recognizer_type: str) -> str:
    text = (tg / "submodules/DrawingUI/Sources/ModeAndSizeComponent.swift").read_text()
    declaration = re.search(r"private var tabSelectionRecognizer: ([^\n]+)", text)
    assignment = re.search(r"^\s*(self\.tabSelectionRecognizer\??\.isEnabled = false)\s*$", text, re.M)
    if declaration is None or assignment is None:
        raise RuntimeError("Installed classic gesture declaration or update is missing")
    kind = declaration[1].replace("TabSelectionRecognizer", recognizer_type)
    return f"""    var tabSelectionRecognizer: {kind}
    func updateClassicGesture() {{
        if AorusOldInterface.isEnabled {{
            {assignment[1]}
        }}
    }}
"""


def check_classic_styles(tg: Path, swiftc: str = "swiftc") -> None:
    source = ["""enum AorusOldInterface { static var isEnabled = false }
struct GlassParams { let isDark: Bool; let isTinted: Bool }
class UIView {}
protocol AorusPluginGlassBackground: AnyObject {}
final class GlassView: UIView, AorusPluginGlassBackground {}
final class GlassBackgroundView: UIView {}
var checks = 0
func expect(_ value: Bool, _ message: String) {
    checks += 1
    precondition(value, message)
}
"""]
    tests = []
    kinds = set()
    count = 0
    for path in sorted((tg / "submodules").rglob("*.swift")):
        text = path.read_text()
        if "import Display" not in text or path.name.startswith("AorusClassic"):
            continue
        for match in re.finditer(r"^([ \t]*)self\.(glass|isGlass) = \2[^\n]*\n", text, re.M):
            name = match[2]
            declarations = list(re.finditer(r"\b(?:let|var)\s+" + name + r"\s*:\s*([^\n=]+)", text[:match.start()]))
            if not declarations:
                raise RuntimeError(f"Missing installed style type: {path}:{name}")
            kind = declarations[-1][1].strip()
            if kind not in ("Bool", "GlassParams?", "UIView & AorusPluginGlassBackground", "GlassBackgroundView?"):
                raise RuntimeError(f"Unverified installed style type: {path}:{name}: {kind}")
            kinds.add(kind)
            prefix = text[:match.start()]
            alias = re.search(r"^[ \t]*let " + name + r" = [^\n]* // AorusGram: classic components\n\Z", prefix, re.M)
            code = (alias[0] if alias else "") + match[0]
            fixture = f"InstalledClassicStyle{count}"
            count += 1
            branch = name if kind == "Bool" else name + " != nil" if kind == "GlassParams?" else "true"
            source.append(f"""struct {fixture} {{
    let {name}: {kind}
    let childrenUseGlass: Bool
    init({name}: {kind}) {{
{code}
        self.childrenUseGlass = {branch}
    }}
}}
""")
            if kind == "Bool":
                tests.append(f"""for enabled in [false, true] {{
    AorusOldInterface.isEnabled = enabled
    for incoming in [false, true] {{
        let value = {fixture}({name}: incoming)
        expect(value.{name} == (incoming && !enabled), "{fixture}: stored flag")
        expect(value.childrenUseGlass == (incoming && !enabled), "{fixture}: constructor children")
    }}
}}
""")
            elif kind == "GlassParams?":
                tests.append(f"""for enabled in [false, true] {{
    AorusOldInterface.isEnabled = enabled
    for incoming: GlassParams? in [nil, GlassParams(isDark: true, isTinted: false), GlassParams(isDark: false, isTinted: true)] {{
        let value = {fixture}({name}: incoming)
        expect(value.childrenUseGlass == (!enabled && incoming != nil), "{fixture}: optional constructor children")
        expect(value.{name}?.isDark == (enabled ? nil : incoming?.isDark), "{fixture}: dark appearance")
        expect(value.{name}?.isTinted == (enabled ? nil : incoming?.isTinted), "{fixture}: tint appearance")
    }}
}}
""")
            elif kind == "GlassBackgroundView?":
                tests.append(f"""for enabled in [false, true] {{
    AorusOldInterface.isEnabled = enabled
    let incoming: GlassBackgroundView? = GlassBackgroundView()
    let value = {fixture}({name}: incoming)
    expect(value.{name} === incoming, "{fixture}: glass view identity")
}}
""")
            else:
                tests.append(f"""for enabled in [false, true] {{
    AorusOldInterface.isEnabled = enabled
    let incoming = GlassView()
    let value = {fixture}({name}: incoming)
    expect(value.{name} === incoming, "{fixture}: view identity")
}}
""")
    if not {"Bool", "GlassParams?", "UIView & AorusPluginGlassBackground"}.issubset(kinds):
        raise RuntimeError(f"Installed style coverage is incomplete: {kinds}")
    # A stored style alone is insufficient: media pickers and attachment panels also
    # construct controls from the incoming argument further down the initializer.
    from aorus_old_interface import _LEGACY_STYLE_SITES, _LEGACY_SECTION_SITES
    sites = [(rel, line) for rel, _, line, _ in _LEGACY_STYLE_SITES]
    sites += [("submodules/TelegramUI/Components/ListSectionComponent/Sources/ListSectionComponent.swift", line) for _, line, _ in _LEGACY_SECTION_SITES]
    seen = {}
    for index, (rel, line) in enumerate(sites):
        text = (tg / rel).read_text()
        name = line.strip().split(" = ")[0].removeprefix("self.")
        pattern = r"^\s*let style = [^\n]+ // AorusGram: classic components\n\s*self\." + name + r" = [^\n]+ // AorusGram: old interface"
        matches = list(re.finditer(pattern, text, re.M))
        key = (rel, name)
        occurrence = seen.get(key, 0)
        seen[key] = occurrence + 1
        if len(matches) <= occurrence:
            raise RuntimeError(f"Constructor children use an unresolved enum style: {rel}:{name}")
        code = matches[occurrence][0]
        section = "ListSectionComponent" in rel
        fixture = f"InstalledClassicEnum{index}"
        source.append(f"""struct {fixture} {{
    enum Style {{ case legacy, glass, plain }}
    let {name}: Style
    let children: Style
    init(style: Style) {{
{code}
        self.children = style
    }}
}}
""")
        tests.append(f"""for enabled in [false, true] {{
    AorusOldInterface.isEnabled = enabled
    for incoming: {fixture}.Style in [.legacy, .glass, .plain] {{
        let value = {fixture}(style: incoming)
        let expected: {fixture}.Style = enabled {'&& incoming == .glass' if section else ''} ? .legacy : incoming
        expect(value.{name} == expected, "{fixture}: enum property")
        expect(value.children == expected, "{fixture}: constructor children match the property")
    }}
}}
""")
    for index, filename in enumerate(("SearchBarNode.swift", "SearchBarPlaceholderNode.swift")):
        text = (tg / "submodules/SearchBarNode/Sources" / filename).read_text()
        match = re.search(r"^\s*let fieldStyle = [^\n]+ // AorusGram: classic components\n\s*self\.fieldStyle = [^\n]+ // AorusGram: old interface", text, re.M)
        if not match:
            raise RuntimeError(f"Search field children use an unresolved style: {filename}")
        source.append(f"""struct InstalledSearchStyle{index} {{
    enum Style {{ case legacy, modern, glass, inlineNavigation }}
    let fieldStyle: Style
    let childStyle: Style
    init(fieldStyle: Style) {{
{match[0]}
        self.childStyle = fieldStyle
    }}
}}
""")
        tests.append(f"""for enabled in [false, true] {{
    AorusOldInterface.isEnabled = enabled
    for incoming: InstalledSearchStyle{index}.Style in [.legacy, .modern, .glass, .inlineNavigation] {{
        let value = InstalledSearchStyle{index}(fieldStyle: incoming)
        let expected: InstalledSearchStyle{index}.Style = enabled && (incoming == .glass || incoming == .inlineNavigation) ? .modern : incoming
        expect(value.fieldStyle == expected, "search field resolves its renderer")
        expect(value.childStyle == expected, "search children share the renderer")
    }}
}}
""")
    source.extend(tests)
    source.append("class InstalledRecognizer { var isEnabled = true }\nclass InstalledGestureOwner {\n" + installed_classic_gesture(tg, "InstalledRecognizer") + "}\n")
    source.append("""for enabled in [false, true] {
    AorusOldInterface.isEnabled = enabled
    let owner = InstalledGestureOwner()
    owner.updateClassicGesture()
    expect(owner.tabSelectionRecognizer == nil, "a missing recognizer stays absent")
    let recognizer = InstalledRecognizer()
    owner.tabSelectionRecognizer = recognizer
    owner.updateClassicGesture()
    expect(recognizer.isEnabled == !enabled, "only the classic path disables a created recognizer")
}
""")
    source.append('print("Installed classic styles passed: \\(checks) assertions")\n')
    with tempfile.TemporaryDirectory(prefix="aorus-classic-styles-") as folder:
        root = Path(folder)
        unit = root / "main.swift"
        binary = root / "classic-styles"
        unit.write_text("\n".join(source))
        subprocess.run([swiftc, "-module-cache-path", str(root / "module-cache"), str(unit), "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True)
    print(f"Compiled {count} installed style assignments across {len(kinds)} Swift types")
