ARCHS = arm64 arm64e
DEBUG = 0
FINALPACKAGE = 1
FOR_RELEASE = 1

TARGET := iphone:clang:latest:14.0

include $(THEOS)/makefiles/common.mk

LIBRARY_NAME = ProtectedApp

ProtectedApp_FILES = Tweak.xm ProtectedAppCore.m ProtectedAppLockViewController.m
ProtectedApp_CFLAGS = -fobjc-arc
ProtectedApp_CCFLAGS = -std=c++11 -fno-rtti -fno-exceptions -DNDEBUG -Os
ProtectedApp_FRAMEWORKS = UIKit Foundation QuartzCore

include $(THEOS_MAKE_PATH)/library.mk

# Invoke this target with the library instance selected so _FILES includes
# every Theos source category and any generated temporary source.
.PHONY: print-protectedapp-files
print-protectedapp-files:
	@printf '%s\n' "$(_FILES)"

clean::
	rm -rf .theos/obj obj
