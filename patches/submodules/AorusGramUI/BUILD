load("@build_bazel_rules_swift//swift:swift.bzl", "swift_library")

config_setting(
    name = "release_build",
    values = {"compilation_mode": "opt"},
)

swift_library(
    name = "AorusGramUI",
    module_name = "AorusGramUI",
    srcs = glob(
        ["Sources/**/*.swift"],
        exclude = [
            "Sources/AntiSpoofManager.swift",
            "Sources/Core/AorusGramBootstrap.swift",
            "Sources/Features/DeletedMessages/DeletedMessagesCache.swift",
        ],
    ),
    # Telegram’s deployment target is below iOS 14; SwiftUI uses .toolbar / ToolbarItem (14+).
    copts = ["-Xfrontend", "-disable-availability-checking"] + select({
        ":release_build": ["-Xfrontend", "-disable-reflection-names"],
        "//conditions:default": [],
    }),
    # No sdk_frameworks here: this rules_swift removed the attribute from
    # swift_library, and Swift autolinking already pulls in the SDK frameworks this
    # module imports — the same way AVFoundation, Photos, Speech and Intents are
    # linked in the builds that shipped.
    deps = [
        "//submodules/AorusGram:AorusGram",
        "//submodules/AorusSessionKDF:AorusSessionKDF",
        "//submodules/SSignalKit/SwiftSignalKit:SwiftSignalKit",
        "//submodules/Display:Display",
        # The UIView properties a plugin's web page sets so that swiping back goes through the
        # page's own history before it closes the page. Display already depends on it.
        "//submodules/UIKitRuntimeUtils:UIKitRuntimeUtils",
        "//submodules/ImageBlur:ImageBlur",
        "//submodules/AsyncDisplayKit:AsyncDisplayKit",
        "//submodules/Postbox:Postbox",
        "//submodules/TelegramCore:TelegramCore",
        "//submodules/AorusFeatureAccess:AorusFeatureAccess",
        # The plugins' MTProto bridge. 13.1 makes TelegramApi visible to TelegramCore alone;
        # scripts/postbox_allowlist.py lets this package see it too.
        "//submodules/TelegramApi:TelegramApi",
        "//submodules/TelegramPresentationData:TelegramPresentationData",
        "//submodules/TelegramUIPreferences:TelegramUIPreferences",
        "//submodules/ItemListUI:ItemListUI",
        "//submodules/ItemListPeerActionItem:ItemListPeerActionItem",
        "//submodules/ItemListPeerItem:ItemListPeerItem",
        "//submodules/PresentationDataUtils:PresentationDataUtils",
        "//submodules/AccountContext:AccountContext",
        # The AorusAI message actions are a native context menu level, built from
        # ContextUI's own items. Nothing in ContextUI's dependency graph reaches back
        # into TelegramUI or PeerInfo, so this cannot close a cycle.
        "//submodules/ContextUI:ContextUI",
        "//submodules/ComponentFlow",
        "//submodules/ActivityIndicator:ActivityIndicator",
        "//submodules/TextFormat:TextFormat",
        "//submodules/AppBundle:AppBundle",
        "//submodules/MediaResources:MediaResources",
        "//submodules/StickerResources:StickerResources",
        "//submodules/AnimatedStickerNode:AnimatedStickerNode",
        "//submodules/AvatarNode:AvatarNode",
        "//submodules/LocalizedPeerData:LocalizedPeerData",
        # The navigation-bar capsule AorusAI's title sits in is Telegram's own, the same
        # one the back button and a chat title use. It is a leaf component over Display and
        # ComponentFlow, so it reaches nothing that could close a cycle back into here.
        "//submodules/TelegramUI/Components/GlassBackgroundComponent",
        "//submodules/TelegramUI/Components/TabBarComponent",
        # The AorusGram screen's search field in the navigation bar is Telegram's own. SearchBarNode
        # sits over Display, the presentation data and the glass; nothing it reaches depends on us.
        "//submodules/SearchBarNode:SearchBarNode",
        # The badge roster, for the author of a Market plugin. A leaf over Display.
        "//submodules/AorusBadge:AorusBadge",
        "//submodules/TelegramUI/Components/EdgeEffect",
        "//submodules/TelegramUI/Components/ItemListDatePickerItem:ItemListDatePickerItem",
        "//submodules/UndoUI:UndoUI",
    ],
    visibility = [
        "//visibility:public",
    ],
)
