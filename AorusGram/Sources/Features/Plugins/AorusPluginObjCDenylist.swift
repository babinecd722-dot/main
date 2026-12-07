/// The typed UIKit properties and singletons available through the plugin compatibility API.
public enum AorusPluginObjCDenylist {
    public static func isAllowedClass(_ name: String) -> Bool {
        singletonSelector(for: name) != nil
    }

    public static func singletonSelector(for className: String) -> String? {
        switch className {
        case "UIApplication": return "sharedApplication"
        case "UIDevice": return "currentDevice"
        case "UIScreen": return "mainScreen"
        default: return nil
        }
    }

    public static func isReadable(className: String, name: String) -> Bool {
        switch (className, name) {
        case ("UIDevice", "model"), ("UIDevice", "systemName"), ("UIDevice", "systemVersion"),
             ("UIDevice", "userInterfaceIdiom"), ("UIDevice", "name"), ("UIDevice", "orientation"),
             ("UIScreen", "scale"), ("UIScreen", "bounds"), ("UIScreen", "nativeScale"),
             ("UIScreen", "nativeBounds"), ("UIScreen", "maximumFramesPerSecond"), ("UIScreen", "brightness"),
             ("UIApplication", "preferredContentSizeCategory"), ("UIApplication", "applicationState"),
             ("UIApplication", "userInterfaceLayoutDirection"):
            return true
        default:
            return false
        }
    }
}
