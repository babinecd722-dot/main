load("@build_bazel_rules_swift//swift:swift.bzl", "swift_library")

config_setting(
    name = "release_build",
    values = {"compilation_mode": "opt"},
)

swift_library(
    name = "AorusBadge",
    module_name = "AorusBadge",
    srcs = glob([
        "Sources/**/*.swift",
    ]),
    copts = select({
        ":release_build": ["-Xfrontend", "-disable-reflection-names"],
        "//conditions:default": [],
    }),
    visibility = [
        "//visibility:public",
    ],
    deps = [
        "//submodules/Display:Display",
    ],
)
