load("@rules_cc//cc:objc_library.bzl", "objc_library")

objc_library(
    name = "AorusSecCore",
    module_name = "AorusSecCore",
    enable_modules = True,
    srcs = ["Sources/AorusSecCore.c"],
    hdrs = ["PublicHeaders/AorusSecCore.h"],
    includes = ["PublicHeaders"],
    copts = [
        "-std=c11",
        "-fvisibility=hidden",
        "-fstack-protector-strong",
        "-O2",
        "-fno-unwind-tables",
    ],
    sdk_frameworks = [
        "Foundation",
        "Security",
    ],
    visibility = ["//visibility:public"],
)
