#import "ProtectedAppCore.h"
#import <objc/runtime.h>
#import <math.h>

static void PAConfigureOpaqueAlertTextField(UITextField *field, NSString *placeholder) {
    if (!field) return;
    field.attributedPlaceholder = [[NSAttributedString alloc] initWithString:(placeholder ?: @"")
                                                                    attributes:@{
        NSForegroundColorAttributeName: [UIColor colorWithWhite:1.0 alpha:0.78]
    }];
    field.backgroundColor = [UIColor colorWithRed:0.075 green:0.090 blue:0.140 alpha:1.0];
    field.opaque = YES;
    field.textColor = UIColor.whiteColor;
    field.tintColor = [UIColor colorWithRed:0.62 green:0.76 blue:1.0 alpha:1.0];
    field.layer.cornerRadius = 8.0;
    field.layer.borderWidth = 0.6;
    field.layer.borderColor = [UIColor colorWithWhite:1.0 alpha:0.22].CGColor;
    field.clipsToBounds = YES;
}

static NSString * const PAStoredStateKey = @"com.tien0246.ProtectedApp";
static NSString * const PATimeoutKey = @"timeoutInterval";
static const NSTimeInterval PAMaximumTimeout = 31536000.0;
static const NSTimeInterval PAMaximumLockout = 1966080.0;
static char PAOverlayWindowKey;
static char PAInternalVisibilityMutationKey;

@interface ProtectedAppSceneSession : NSObject
@property (nonatomic, weak) UIWindowScene *scene;
@property (nonatomic, strong) NSHashTable<UIWindow *> *applicationWindows;
@property (nonatomic, strong) NSMapTable<UIWindow *, NSNumber *> *visibilityToRestore;
@property (nonatomic, weak) UIWindow *keyApplicationWindow;
@property (nonatomic, strong) UIWindow *lockWindow;
@property (nonatomic, strong) ProtectedAppLockViewController *lockViewController;
@property (nonatomic, strong) NSDate *lastInactiveDate;
@property (nonatomic, assign) BOOL hasAuthenticated;
@property (nonatomic, assign) BOOL requiresPasscode;
@property (nonatomic, assign) BOOL privacyOnly;
@end

@implementation ProtectedAppSceneSession
- (instancetype)init {
    self = [super init];
    if (self) {
        _applicationWindows = [NSHashTable weakObjectsHashTable];
        _visibilityToRestore = [NSMapTable weakToStrongObjectsMapTable];
    }
    return self;
}
@end

@interface ProtectedAppCoordinator (ProtectedAppVisibilityTracking)
- (BOOL)recordRequestedVisibility:(BOOL)hidden forWindow:(UIWindow *)window;
- (BOOL)prepareApplicationWindowForMakeKeyAndVisible:(UIWindow *)window;
- (BOOL)prepareApplicationWindowForUnhide:(UIWindow *)window;
@end

@interface UIWindow (ProtectedAppHook)
- (void)pa_protected_makeKeyAndVisible;
- (void)pa_protected_setHidden:(BOOL)hidden;
@end

@implementation UIWindow (ProtectedAppHook)
- (void)pa_protected_makeKeyAndVisible {
    if ([objc_getAssociatedObject(self, &PAOverlayWindowKey) boolValue]) {
        [self pa_protected_makeKeyAndVisible];
        return;
    }

    ProtectedAppCoordinator *coordinator = [ProtectedAppCoordinator sharedInstance];
    // Cover a protected app window before UIKit can make it visible. Keep
    // the original call in the chain so earlier third-party hooks still run.
    // The setHidden: gate suppresses UIKit's normal unhide request; the final
    // reconciliation reasserts the overlay and its key-window status.
    if ([coordinator prepareApplicationWindowForMakeKeyAndVisible:self]) {
        [self pa_protected_makeKeyAndVisible];
        [coordinator handleApplicationWindow:self];
        return;
    }

    [self pa_protected_makeKeyAndVisible];
    // A UIWindow subclass that completely replaces makeKeyAndVisible:
    // or setHidden: without calling super can bypass these base-class hooks.
    // Notification and scene reconciliation are secondary discovery paths;
    // they cannot guarantee zero-frame exposure for a subclass bypass.
    [coordinator handleApplicationWindow:self];
}

- (void)pa_protected_setHidden:(BOOL)hidden {
    if ([objc_getAssociatedObject(self, &PAOverlayWindowKey) boolValue] ||
        [objc_getAssociatedObject(self, &PAInternalVisibilityMutationKey) boolValue]) {
        [self pa_protected_setHidden:hidden];
        return;
    }

    ProtectedAppCoordinator *coordinator = [ProtectedAppCoordinator sharedInstance];
    // Apps can show a window by setting hidden = NO without calling
    // makeKeyAndVisible. Preflight that path before UIKit exposes the window.
    if (!hidden) [coordinator prepareApplicationWindowForUnhide:self];

    BOOL covered = [coordinator recordRequestedVisibility:hidden forWindow:self];
    // Keep a covered application window hidden even when the app requests
    // visibility. The requested state is recorded for restoration on unlock.
    [self pa_protected_setHidden:covered ? YES : hidden];
}
@end

@interface ProtectedAppCoordinator ()
@property (nonatomic, strong) NSMapTable<UIWindowScene *, ProtectedAppSceneSession *> *sceneSessions;
@property (nonatomic, strong) ProtectedAppSceneSession *legacySession;
@property (nonatomic, copy) NSString *passcode;
@property (nonatomic, assign) NSInteger failedAttempts;
@property (nonatomic, strong) NSDate *lockoutEndDate;
@property (nonatomic, assign) NSTimeInterval timeoutInterval;
- (void)setWindow:(UIWindow *)window hiddenForPrivacyGate:(BOOL)hidden;
@end

@implementation ProtectedAppCoordinator

+ (instancetype)sharedInstance {
    static ProtectedAppCoordinator *coordinator;
    static dispatch_once_t onceToken;
    dispatch_once(&onceToken, ^{
        coordinator = [[self alloc] init];
    });
    return coordinator;
}

+ (void)install {
    static dispatch_once_t onceToken;
    dispatch_once(&onceToken, ^{
        [self sharedInstance];
        // Keep the hook local to UIWindow even if UIKit implements this
        // selector on a superclass in a particular OS release.
        Method inheritedMakeKeyAndVisible =
            class_getInstanceMethod(UIWindow.class, @selector(makeKeyAndVisible));
        if (inheritedMakeKeyAndVisible) {
            class_addMethod(UIWindow.class, @selector(makeKeyAndVisible),
                            method_getImplementation(inheritedMakeKeyAndVisible),
                            method_getTypeEncoding(inheritedMakeKeyAndVisible));
        }
        Method original = class_getInstanceMethod(UIWindow.class, @selector(makeKeyAndVisible));
        Method replacement = class_getInstanceMethod(UIWindow.class, @selector(pa_protected_makeKeyAndVisible));
        if (original && replacement) method_exchangeImplementations(original, replacement);

        // setHidden: is declared by UIView on some UIKit releases. Add a
        // UIWindow-local override before exchanging implementations so this
        // hook never replaces UIView's setter for every view in the process.
        Method inheritedHidden = class_getInstanceMethod(UIWindow.class, @selector(setHidden:));
        if (inheritedHidden) {
            class_addMethod(UIWindow.class, @selector(setHidden:),
                            method_getImplementation(inheritedHidden),
                            method_getTypeEncoding(inheritedHidden));
        }
        Method hiddenOriginal = class_getInstanceMethod(UIWindow.class, @selector(setHidden:));
        Method hiddenReplacement = class_getInstanceMethod(UIWindow.class, @selector(pa_protected_setHidden:));
        if (hiddenOriginal && hiddenReplacement) {
            method_exchangeImplementations(hiddenOriginal, hiddenReplacement);
        }
    });
}

- (instancetype)init {
    self = [super init];
    if (self) {
        _sceneSessions = [NSMapTable strongToStrongObjectsMapTable];
        [self loadStoredState];

        NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
        [center addObserver:self selector:@selector(sceneDidActivate:) name:UISceneDidActivateNotification object:nil];
        [center addObserver:self selector:@selector(sceneWillDeactivate:) name:UISceneWillDeactivateNotification object:nil];
        [center addObserver:self selector:@selector(sceneDidEnterBackground:) name:UISceneDidEnterBackgroundNotification object:nil];
        [center addObserver:self selector:@selector(sceneDidDisconnect:) name:UISceneDidDisconnectNotification object:nil];
        [center addObserver:self selector:@selector(applicationWillResignActive:) name:UIApplicationWillResignActiveNotification object:nil];
        [center addObserver:self selector:@selector(applicationDidBecomeActive:) name:UIApplicationDidBecomeActiveNotification object:nil];
        [center addObserver:self selector:@selector(windowDidBecomeVisible:) name:UIWindowDidBecomeVisibleNotification object:nil];
        [center addObserver:self selector:@selector(windowDidBecomeKey:) name:UIWindowDidBecomeKeyNotification object:nil];
    }
    return self;
}

#pragma mark - Window and scene ownership

- (ProtectedAppSceneSession *)sessionForScene:(UIWindowScene *)scene create:(BOOL)create {
    if (!scene) return nil;
    ProtectedAppSceneSession *session = [self.sceneSessions objectForKey:scene];
    if (!session && create) {
        session = [[ProtectedAppSceneSession alloc] init];
        session.scene = scene;
        [self.sceneSessions setObject:session forKey:scene];
    }
    return session;
}

- (ProtectedAppSceneSession *)sessionForController:(ProtectedAppLockViewController *)controller {
    if (self.legacySession.lockViewController == controller) return self.legacySession;
    for (ProtectedAppSceneSession *session in self.sceneSessions.objectEnumerator) {
        if (session.lockViewController == controller) return session;
    }
    return nil;
}

- (void)setWindow:(UIWindow *)window hiddenForPrivacyGate:(BOOL)hidden {
    if (!window) return;
    // Use a nesting depth rather than a boolean. UIKit or another injected
    // observer may re-enter visibility handling before the outer setter exits.
    NSUInteger mutationDepth =
        [objc_getAssociatedObject(window, &PAInternalVisibilityMutationKey) unsignedIntegerValue];
    objc_setAssociatedObject(window, &PAInternalVisibilityMutationKey, @(mutationDepth + 1),
                             OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    @try {
        window.hidden = hidden;
    } @finally {
        if (mutationDepth > 0) {
            objc_setAssociatedObject(window, &PAInternalVisibilityMutationKey, @(mutationDepth),
                                     OBJC_ASSOCIATION_RETAIN_NONATOMIC);
        } else {
            objc_setAssociatedObject(window, &PAInternalVisibilityMutationKey, nil,
                                     OBJC_ASSOCIATION_RETAIN_NONATOMIC);
        }
    }
}

- (BOOL)recordRequestedVisibility:(BOOL)hidden forWindow:(UIWindow *)window {
    if (!window || [objc_getAssociatedObject(window, &PAOverlayWindowKey) boolValue]) return NO;

    ProtectedAppSceneSession *session = nil;
    if (window.windowScene) {
        session = [self.sceneSessions objectForKey:window.windowScene];
    } else if (self.legacySession &&
               [self.legacySession.applicationWindows containsObject:window]) {
        session = self.legacySession;
    }

    if (!session || ![session.applicationWindows containsObject:window] ||
        ![session.visibilityToRestore objectForKey:window]) {
        return NO;
    }

    [session.visibilityToRestore setObject:@(!hidden) forKey:window];
    return YES;
}

- (void)windowDidBecomeVisible:(NSNotification *)notification {
    UIWindow *window = [notification.object isKindOfClass:UIWindow.class] ? notification.object : nil;
    if (!window || window.hidden ||
        [objc_getAssociatedObject(window, &PAOverlayWindowKey) boolValue]) return;
    [self handleApplicationWindow:window];
}

- (void)windowDidBecomeKey:(NSNotification *)notification {
    UIWindow *window = [notification.object isKindOfClass:UIWindow.class] ? notification.object : nil;
    if (!window || [objc_getAssociatedObject(window, &PAOverlayWindowKey) boolValue]) return;
    if (![NSThread isMainThread]) {
        dispatch_async(dispatch_get_main_queue(), ^{ [self windowDidBecomeKey:notification]; });
        return;
    }

    ProtectedAppSceneSession *session = nil;
    if (window.windowScene) {
        session = [self.sceneSessions objectForKey:window.windowScene];
    } else if (self.legacySession &&
               [self.legacySession.applicationWindows containsObject:window]) {
        session = self.legacySession;
    }
    if (!session || ![session.applicationWindows containsObject:window] || !window.isKeyWindow) return;
    // Track direct makeKeyWindow calls too; they do not pass through the
    // makeKeyAndVisible hook, but UIKit still reports the key-window change.
    session.keyApplicationWindow = window;
}

- (BOOL)prepareApplicationWindowForMakeKeyAndVisible:(UIWindow *)window {
    if (!window || ![NSThread isMainThread] ||
        fabs(window.windowLevel - UIWindowLevelNormal) > 0.5) {
        return NO;
    }

    ProtectedAppSceneSession *session = nil;
    if (window.windowScene) {
        session = [self sessionForScene:window.windowScene create:YES];
    } else {
        if (!self.legacySession) self.legacySession = [[ProtectedAppSceneSession alloc] init];
        session = self.legacySession;
    }
    if (!session) return NO;

    BOOL shouldCover = !session.hasAuthenticated || session.requiresPasscode ||
                       session.privacyOnly || [self isLockedOut];
    if (!shouldCover) return NO;

    // makeKeyAndVisible expresses the app's intent to show and focus this
    // window. Save that intent before covering it; otherwise a newly-created
    // hidden window would be mistaken for an app-requested hidden window.
    [session.applicationWindows addObject:window];
    session.keyApplicationWindow = window;
    [session.visibilityToRestore setObject:@YES forKey:window];

    if (window.rootViewController) {
        [self handleApplicationWindow:window];
    } else {
        // Some apps make a window visible before assigning its root controller.
        // Cover it now so a later root-controller assignment cannot expose UI.
        if (!session.hasAuthenticated || [self isLockedOut]) {
            session.requiresPasscode = YES;
            session.privacyOnly = NO;
        }
        [self coverSession:session];
    }
    return YES;
}

- (BOOL)prepareApplicationWindowForUnhide:(UIWindow *)window {
    if (!window || ![NSThread isMainThread] ||
        fabs(window.windowLevel - UIWindowLevelNormal) > 0.5) {
        return NO;
    }

    ProtectedAppSceneSession *session = nil;
    if (window.windowScene) {
        session = [self sessionForScene:window.windowScene create:YES];
    } else {
        if (!self.legacySession) self.legacySession = [[ProtectedAppSceneSession alloc] init];
        session = self.legacySession;
    }
    if (!session) return NO;

    BOOL shouldCover = !session.hasAuthenticated || session.requiresPasscode ||
                       session.privacyOnly || [self isLockedOut];
    if (!shouldCover) return NO;

    [session.applicationWindows addObject:window];
    if (window.isKeyWindow) session.keyApplicationWindow = window;
    [session.visibilityToRestore setObject:@YES forKey:window];

    if (!session.hasAuthenticated || [self isLockedOut]) {
        session.requiresPasscode = YES;
        session.privacyOnly = NO;
    }
    [self coverSession:session];
    return YES;
}

- (void)handleApplicationWindow:(UIWindow *)window {
    if (!window) return;
    if (![NSThread isMainThread]) {
        dispatch_async(dispatch_get_main_queue(), ^{ [self handleApplicationWindow:window]; });
        return;
    }

    // Only manage ordinary app windows. Keyboard, alert, and system-owned windows
    // are not application content windows and must not enter this gate.
    if (fabs(window.windowLevel - UIWindowLevelNormal) > 0.5) return;

    ProtectedAppSceneSession *session = nil;
    if (window.windowScene) {
        session = [self sessionForScene:window.windowScene create:YES];
    } else {
        if (!self.legacySession) self.legacySession = [[ProtectedAppSceneSession alloc] init];
        session = self.legacySession;
    }
    [session.applicationWindows addObject:window];
    if (window.isKeyWindow || !session.keyApplicationWindow) {
        session.keyApplicationWindow = window;
    }

    if (!session.hasAuthenticated || session.requiresPasscode || [self isLockedOut]) {
        session.requiresPasscode = YES;
        session.privacyOnly = NO;
        [self coverSession:session];
    } else if (session.privacyOnly) {
        [self coverSession:session];
    }
}

- (void)coverSession:(ProtectedAppSceneSession *)session {
    if (!session) return;
    for (UIWindow *window in session.applicationWindows.allObjects) {
        if (!window || window == session.lockWindow) continue;
        // Snapshot both visible and already-hidden windows. While covered, the
        // setHidden: hook tracks subsequent app requests without exposing content.
        if (![session.visibilityToRestore objectForKey:window]) {
            [session.visibilityToRestore setObject:@(!window.hidden) forKey:window];
        }
        [self setWindow:window hiddenForPrivacyGate:YES];
    }
    [self presentLockWindowForSession:session];
}

- (void)presentLockWindowForSession:(ProtectedAppSceneSession *)session {
    if (!session) return;

    if (!session.lockWindow) {
        UIWindow *referenceWindow = session.applicationWindows.allObjects.firstObject;
        UIWindow *lockWindow = nil;
        if (session.scene) {
            lockWindow = [[UIWindow alloc] initWithWindowScene:session.scene];
        } else {
            CGRect frame = referenceWindow ? referenceWindow.bounds : CGRectZero;
            lockWindow = [[UIWindow alloc] initWithFrame:frame];
        }
        if (!lockWindow) return;

        lockWindow.windowLevel = UIWindowLevelAlert + 99;
        lockWindow.backgroundColor = UIColor.blackColor;
        ProtectedAppLockViewController *controller = [[ProtectedAppLockViewController alloc] init];
        controller.delegate = self;
        lockWindow.rootViewController = controller;
        objc_setAssociatedObject(lockWindow, &PAOverlayWindowKey, @YES, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
        session.lockWindow = lockWindow;
        session.lockViewController = controller;
    }

    UIWindow *referenceWindow = session.applicationWindows.allObjects.firstObject;
    if (!session.scene && referenceWindow && !CGRectIsEmpty(referenceWindow.bounds)) {
        session.lockWindow.frame = referenceWindow.bounds;
    }

    [session.lockViewController setPrivacyOnly:session.privacyOnly && !session.requiresPasscode];
    [session.lockViewController setLockoutUntil:[self isLockedOut] ? self.lockoutEndDate : nil];
    session.lockWindow.hidden = NO;
    [session.lockWindow makeKeyAndVisible];
}

- (void)releaseSession:(ProtectedAppSceneSession *)session {
    if (!session) return;
    session.requiresPasscode = NO;
    session.privacyOnly = NO;
    session.lastInactiveDate = nil;
    [session.lockViewController clearEntry];
    [session.lockViewController stopCountdown];
    session.lockWindow.hidden = YES;

    NSArray<UIWindow *> *windows = session.applicationWindows.allObjects;
    UIWindow *keyWindow = session.keyApplicationWindow;
    if (!keyWindow || ![session.applicationWindows containsObject:keyWindow] ||
        ![[session.visibilityToRestore objectForKey:keyWindow] boolValue] ||
        (session.scene && keyWindow.windowScene != session.scene) ||
        (!session.scene && keyWindow.windowScene != nil)) {
        keyWindow = nil;
        for (UIWindow *window in windows) {
            if ([[session.visibilityToRestore objectForKey:window] boolValue] &&
                (!session.scene || window.windowScene == session.scene) &&
                (session.scene || window.windowScene == nil)) {
                keyWindow = window;
                break;
            }
        }
    }

    for (UIWindow *window in windows) {
        if (!window) continue;
        if (session.scene && window.windowScene != session.scene) continue;
        if (!session.scene && window.windowScene != nil) continue;
        BOOL shouldBeVisible = [[session.visibilityToRestore objectForKey:window] boolValue];
        [self setWindow:window hiddenForPrivacyGate:!shouldBeVisible];
    }

    [session.visibilityToRestore removeAllObjects];
    if (keyWindow) {
        session.keyApplicationWindow = keyWindow;
        [keyWindow makeKeyAndVisible];
    }
}

- (void)sceneDidActivate:(NSNotification *)notification {
    UIWindowScene *scene = [notification.object isKindOfClass:UIWindowScene.class] ? notification.object : nil;
    if (!scene) return;
    ProtectedAppSceneSession *session = [self sessionForScene:scene create:YES];

    // Reconcile windows that already belong to this scene. A scene may be
    // reactivated with existing windows before another visibility notification
    // is observed, so the privacy gate must not depend only on future hooks.
    // Covering the first app window can create the lock overlay in this
    // scene. Iterate over a stable snapshot so adding that window cannot
    // mutate the collection being enumerated.
    NSArray<UIWindow *> *sceneWindows = [scene.windows copy];
    for (UIWindow *window in sceneWindows) {
        if (fabs(window.windowLevel - UIWindowLevelNormal) <= 0.5) {
            [self handleApplicationWindow:window];
        }
    }

    if (!session.hasAuthenticated || [self isLockedOut]) {
        session.requiresPasscode = YES;
    } else if (session.privacyOnly && session.lastInactiveDate) {
        NSTimeInterval elapsed = -[session.lastInactiveDate timeIntervalSinceNow];
        if (elapsed >= self.timeoutInterval) session.requiresPasscode = YES;
    }

    if (session.requiresPasscode) {
        session.privacyOnly = NO;
        [self coverSession:session];
    } else if (session.privacyOnly) {
        [self releaseSession:session];
    }
}

- (void)sceneWillDeactivate:(NSNotification *)notification {
    UIWindowScene *scene = [notification.object isKindOfClass:UIWindowScene.class] ? notification.object : nil;
    if (!scene) return;
    ProtectedAppSceneSession *session = [self sessionForScene:scene create:NO];
    if (!session) return;
    if (session.lockViewController.presentedViewController) {
        [session.lockViewController dismissViewControllerAnimated:NO completion:nil];
    }
    [session.lockViewController clearEntry];

    if (session.hasAuthenticated && !session.requiresPasscode && ![self isLockedOut]) {
        if (!session.lastInactiveDate) session.lastInactiveDate = [NSDate date];
        session.privacyOnly = YES;
    }
    [self coverSession:session];
}

- (void)sceneDidEnterBackground:(NSNotification *)notification {
    UIWindowScene *scene = [notification.object isKindOfClass:UIWindowScene.class] ? notification.object : nil;
    ProtectedAppSceneSession *session = [self sessionForScene:scene create:NO];
    if (!session) return;

    // Do not rely solely on sceneWillDeactivate ordering: backgrounding itself
    // must clear transient input and keep every tracked app window covered.
    if (!session.lastInactiveDate) session.lastInactiveDate = [NSDate date];
    if (session.lockViewController.presentedViewController) {
        [session.lockViewController dismissViewControllerAnimated:NO completion:nil];
    }
    [session.lockViewController clearEntry];

    if (session.hasAuthenticated && !session.requiresPasscode && ![self isLockedOut]) {
        session.privacyOnly = YES;
    } else {
        session.requiresPasscode = YES;
        session.privacyOnly = NO;
    }
    [self coverSession:session];
}

- (void)sceneDidDisconnect:(NSNotification *)notification {
    UIWindowScene *scene = [notification.object isKindOfClass:UIWindowScene.class] ? notification.object : nil;
    if (!scene) return;
    ProtectedAppSceneSession *session = [self sessionForScene:scene create:NO];
    if (session.lockViewController.presentedViewController) {
        [session.lockViewController dismissViewControllerAnimated:NO completion:nil];
    }
    [session.lockViewController clearEntry];
    [session.lockViewController stopCountdown];
    UIWindow *lockWindow = session.lockWindow;
    ProtectedAppLockViewController *lockController = session.lockViewController;
    lockWindow.hidden = YES;
    lockWindow.rootViewController = nil;
    lockController.delegate = nil;
    session.lockWindow = nil;
    session.lockViewController = nil;
    [session.applicationWindows removeAllObjects];
    [session.visibilityToRestore removeAllObjects];
    session.keyApplicationWindow = nil;
    [self.sceneSessions removeObjectForKey:scene];
}

- (BOOL)hasConnectedSceneSessions {
    return self.sceneSessions.count > 0;
}

- (void)applicationWillResignActive:(NSNotification *)notification {
    if ([self hasConnectedSceneSessions]) return;
    ProtectedAppSceneSession *session = self.legacySession;
    if (!session) return;
    if (session.lockViewController.presentedViewController) {
        [session.lockViewController dismissViewControllerAnimated:NO completion:nil];
    }
    [session.lockViewController clearEntry];
    if (session.hasAuthenticated && !session.requiresPasscode && ![self isLockedOut]) {
        if (!session.lastInactiveDate) session.lastInactiveDate = [NSDate date];
        session.privacyOnly = YES;
    }
    [self coverSession:session];
}

- (void)applicationDidBecomeActive:(NSNotification *)notification {
    if ([self hasConnectedSceneSessions]) return;
    ProtectedAppSceneSession *session = self.legacySession;
    if (!session) return;

    if (!session.hasAuthenticated || [self isLockedOut]) {
        session.requiresPasscode = YES;
    } else if (session.privacyOnly && session.lastInactiveDate &&
               -[session.lastInactiveDate timeIntervalSinceNow] >= self.timeoutInterval) {
        session.requiresPasscode = YES;
    }

    if (session.requiresPasscode) {
        session.privacyOnly = NO;
        [self coverSession:session];
    } else if (session.privacyOnly) {
        [self releaseSession:session];
    }
}

#pragma mark - Passcode and lockout

- (void)loadStoredState {
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    id storedObject = [defaults objectForKey:PAStoredStateKey];
    BOOL normalizeStoredState = ![storedObject isKindOfClass:NSDictionary.class];
    NSDictionary *stored = [storedObject isKindOfClass:NSDictionary.class] ? storedObject : @{};

    NSString *savedPasscode = stored[@"passcode"];
    BOOL validSavedPasscode = [self isValidPasscode:savedPasscode];
    self.passcode = validSavedPasscode ? savedPasscode : @"0000";
    if (!validSavedPasscode) normalizeStoredState = YES;

    id storedAttempts = stored[@"failedAttempts"];
    NSInteger attempts = 0;
    if ([storedAttempts isKindOfClass:NSNumber.class]) {
        double attemptsValue = [storedAttempts doubleValue];
        if (isfinite(attemptsValue)) {
            attempts = attemptsValue <= 0 ? 0 : (attemptsValue >= 20 ? 20 : (NSInteger)attemptsValue);
            if (attemptsValue != (double)attempts) normalizeStoredState = YES;
        } else {
            normalizeStoredState = YES;
        }
    } else {
        normalizeStoredState = YES;
    }
    self.failedAttempts = attempts;

    id lockout = stored[@"lockoutEndTime"];
    NSDate *storedLockoutDate = nil;
    if ([lockout isKindOfClass:NSDate.class]) {
        storedLockoutDate = lockout;
    } else if ([lockout isKindOfClass:NSNumber.class]) {
        NSTimeInterval timestamp = [lockout doubleValue];
        if (isfinite(timestamp) && timestamp > 0) {
            storedLockoutDate = [NSDate dateWithTimeIntervalSince1970:timestamp];
        }
    }

    BOOL normalizeStoredLockout = lockout != nil;
    if (lockout != nil && !storedLockoutDate) normalizeStoredState = YES;
    if (storedLockoutDate) {
        NSTimeInterval remaining = [storedLockoutDate timeIntervalSinceNow];
        if (isfinite(remaining) && remaining > 0) {
            NSTimeInterval boundedRemaining = MIN(remaining, PAMaximumLockout);
            self.lockoutEndDate = [NSDate dateWithTimeIntervalSinceNow:boundedRemaining];
            normalizeStoredLockout = remaining > PAMaximumLockout;
        }
    }

    NSTimeInterval timeout = [defaults doubleForKey:PATimeoutKey];
    self.timeoutInterval = (isfinite(timeout) && timeout > 0 && timeout <= PAMaximumTimeout) ? timeout : 15.0;

    // Persist the normalized absolute deadline (or remove an expired/invalid
    // value) so relaunching cannot repeatedly restart the maximum lockout.
    if (normalizeStoredLockout || normalizeStoredState) [self saveStoredState];
}

- (void)saveStoredState {
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    id existingState = [defaults objectForKey:PAStoredStateKey];
    NSMutableDictionary *stored = [existingState isKindOfClass:NSDictionary.class]
        ? [existingState mutableCopy]
        : [NSMutableDictionary dictionary];
    stored[@"passcode"] = self.passcode ?: @"0000";
    stored[@"failedAttempts"] = @(MAX(0, self.failedAttempts));
    if (self.lockoutEndDate) stored[@"lockoutEndTime"] = self.lockoutEndDate;
    else [stored removeObjectForKey:@"lockoutEndTime"];
    [defaults setObject:stored forKey:PAStoredStateKey];
}

- (BOOL)isValidPasscode:(NSString *)passcode {
    if (![passcode isKindOfClass:NSString.class] || passcode.length != 4) return NO;
    for (NSUInteger index = 0; index < passcode.length; index++) {
        unichar character = [passcode characterAtIndex:index];
        if (character < '0' || character > '9') return NO;
    }
    return YES;
}

- (BOOL)isLockedOut {
    if (!self.lockoutEndDate) return NO;
    if ([self.lockoutEndDate timeIntervalSinceNow] > 0) return YES;
    self.lockoutEndDate = nil;
    [self saveStoredState];

    // The local countdown timer may have been paused while another scene was
    // foregrounded. Once any caller observes expiry, clear every cached
    // controller deadline so no scene remains visually locked out.
    for (ProtectedAppSceneSession *session in self.sceneSessions.objectEnumerator) {
        [session.lockViewController clearEntry];
        [session.lockViewController setLockoutUntil:nil];
    }
    if (self.legacySession) {
        [self.legacySession.lockViewController clearEntry];
        [self.legacySession.lockViewController setLockoutUntil:nil];
    }
    return NO;
}

- (void)registerFailedAttemptForSession:(ProtectedAppSceneSession *)session {
    self.failedAttempts = MIN(20, self.failedAttempts + 1);
    if (self.failedAttempts >= 5) {
        NSInteger exponent = MIN(15, MAX(0, self.failedAttempts - 5));
        NSTimeInterval duration = MIN(PAMaximumLockout, 60.0 * pow(2.0, exponent));
        self.lockoutEndDate = [NSDate dateWithTimeIntervalSinceNow:duration];
        [self saveStoredState];
        [self coverAllSessionsForLockout];
    } else {
        [self saveStoredState];
        [session.lockViewController showErrorMessage:@"Incorrect passcode"];
    }
}

- (void)synchronizeLockoutStateAcrossSessions {
    NSDate *lockoutDate = [self isLockedOut] ? self.lockoutEndDate : nil;
    for (ProtectedAppSceneSession *session in self.sceneSessions.objectEnumerator) {
        [session.lockViewController clearEntry];
        [session.lockViewController setLockoutUntil:lockoutDate];
    }
    if (self.legacySession) {
        [self.legacySession.lockViewController clearEntry];
        [self.legacySession.lockViewController setLockoutUntil:lockoutDate];
    }
}

- (void)coverAllSessionsForLockout {
    for (ProtectedAppSceneSession *session in self.sceneSessions.objectEnumerator) {
        session.requiresPasscode = YES;
        session.privacyOnly = NO;
        if (session.lockViewController.presentedViewController) {
            [session.lockViewController dismissViewControllerAnimated:NO completion:nil];
        }
        [session.lockViewController clearEntry];
        [self coverSession:session];
    }
    if (self.legacySession) {
        self.legacySession.requiresPasscode = YES;
        self.legacySession.privacyOnly = NO;
        if (self.legacySession.lockViewController.presentedViewController) {
            [self.legacySession.lockViewController dismissViewControllerAnimated:NO completion:nil];
        }
        [self.legacySession.lockViewController clearEntry];
        [self coverSession:self.legacySession];
    }
}

- (void)lockViewController:(ProtectedAppLockViewController *)controller didSubmitPasscode:(NSString *)passcode {
    ProtectedAppSceneSession *session = [self sessionForController:controller];
    if (!session) return;

    if ([self isLockedOut]) {
        [controller setLockoutUntil:self.lockoutEndDate];
        return;
    }

    if ([passcode isEqualToString:self.passcode]) {
        self.failedAttempts = 0;
        self.lockoutEndDate = nil;
        [self saveStoredState];
        [self synchronizeLockoutStateAcrossSessions];
        session.hasAuthenticated = YES;
        [self releaseSession:session];
    } else {
        [self registerFailedAttemptForSession:session];
    }
}

#pragma mark - Settings

- (void)lockViewControllerDidRequestSettings:(ProtectedAppLockViewController *)controller {
    ProtectedAppSceneSession *session = [self sessionForController:controller];
    if (!session || [self isLockedOut] || controller.presentedViewController) return;

    UIAlertController *options = [UIAlertController alertControllerWithTitle:@"ProtectedAPP YikeShu中英文版密码锁"
                                                                     message:@"设置 / Settings"
                                                              preferredStyle:UIAlertControllerStyleActionSheet];
    __weak typeof(self) weakSelf = self;
    __weak typeof(session) weakSession = session;
    [options addAction:[UIAlertAction actionWithTitle:@"修改密码 / Change Passcode" style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *action) {
        ProtectedAppCoordinator *strongSelf = weakSelf;
        ProtectedAppSceneSession *strongSession = weakSession;
        if (!strongSelf || !strongSession) return;
        [strongSelf showChangePasscodeForSession:strongSession];
    }]];
    [options addAction:[UIAlertAction actionWithTitle:@"修改超时 / Change Timeout" style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *action) {
        ProtectedAppCoordinator *strongSelf = weakSelf;
        ProtectedAppSceneSession *strongSession = weakSession;
        if (!strongSelf || !strongSession) return;
        [strongSelf showChangeTimeoutForSession:strongSession];
    }]];
    [options addAction:[UIAlertAction actionWithTitle:@"取消 / Cancel" style:UIAlertActionStyleCancel handler:nil]];
    options.popoverPresentationController.sourceView = controller.view;
    options.popoverPresentationController.sourceRect = CGRectMake(CGRectGetMidX(controller.view.bounds),
                                                                    CGRectGetMaxY(controller.view.bounds) - 24, 1, 1);
    [controller presentViewController:options animated:YES completion:nil];
}

- (BOOL)canPresentInSession:(ProtectedAppSceneSession *)session controller:(ProtectedAppLockViewController *)controller {
    if (!session || !controller || !session.lockWindow || session.lockWindow.hidden) return NO;
    if (controller != session.lockViewController || controller.viewIfLoaded.window != session.lockWindow) return NO;
    if (session.scene && session.scene.activationState != UISceneActivationStateForegroundActive) return NO;
    if (!session.scene && UIApplication.sharedApplication.applicationState != UIApplicationStateActive) return NO;
    return YES;
}

- (void)showChangePasscodeForSession:(ProtectedAppSceneSession *)session {
    if ([self isLockedOut] || ![self canPresentInSession:session controller:session.lockViewController]) return;
    UIAlertController *alert = [UIAlertController alertControllerWithTitle:@"修改密码 / Change Passcode"
                                                                   message:@"输入当前密码，并设置新的四位数字密码。\nEnter your current passcode and choose a new four-digit passcode."
                                                            preferredStyle:UIAlertControllerStyleAlert];
    NSArray<NSString *> *placeholders = @[@"当前密码 / Current Passcode", @"新密码 / New Passcode", @"确认新密码 / Confirm New Passcode"];
    for (NSString *placeholder in placeholders) {
        [alert addTextFieldWithConfigurationHandler:^(UITextField *field) {
            PAConfigureOpaqueAlertTextField(field, placeholder);
            field.secureTextEntry = YES;
            field.keyboardType = UIKeyboardTypeNumberPad;
        }];
    }
    [alert addAction:[UIAlertAction actionWithTitle:@"取消 / Cancel" style:UIAlertActionStyleCancel handler:nil]];
    __weak typeof(self) weakSelf = self;
    __weak typeof(session) weakSession = session;
    __weak UIAlertController *weakAlert = alert;
    [alert addAction:[UIAlertAction actionWithTitle:@"修改 / Change" style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *action) {
        ProtectedAppCoordinator *strongSelf = weakSelf;
        ProtectedAppSceneSession *strongSession = weakSession;
        UIAlertController *strongAlert = weakAlert;
        if (!strongSelf || !strongSession || !strongAlert || [strongSelf isLockedOut] ||
            ![strongSelf canPresentInSession:strongSession controller:strongSession.lockViewController]) return;
        NSString *current = strongAlert.textFields[0].text ?: @"";
        NSString *next = strongAlert.textFields[1].text ?: @"";
        NSString *confirm = strongAlert.textFields[2].text ?: @"";
        if (![current isEqualToString:strongSelf.passcode]) {
            [strongSelf registerFailedAttemptForSession:strongSession];
            if (![strongSelf isLockedOut]) {
                [strongSelf showMessage:@"当前密码错误 / Incorrect Current Passcode"
                                message:@"输入的当前密码不正确。\nThe current passcode is incorrect."
                                session:strongSession];
            }
            return;
        }

        if (![strongSelf isValidPasscode:next]) {
            [strongSelf showMessage:@"新密码无效 / Invalid New Passcode"
                            message:@"新密码必须恰好为四位数字。\nChoose a new passcode containing exactly four digits."
                            session:strongSession];
            return;
        }

        if (![next isEqualToString:confirm]) {
            [strongSelf showMessage:@"两次密码不一致 / Passcodes Do Not Match"
                            message:@"新密码与确认密码不一致。\nThe new passcode and confirmation do not match."
                            session:strongSession];
            return;
        }

        strongSelf.passcode = next;
        strongSelf.failedAttempts = 0;
        strongSelf.lockoutEndDate = nil;
        [strongSelf saveStoredState];
        [strongSelf synchronizeLockoutStateAcrossSessions];
        [strongSelf showMessage:@"修改成功 / Success" message:@"密码已修改。\nYour passcode has been changed." session:strongSession];
    }]];
    dispatch_async(dispatch_get_main_queue(), ^{
        ProtectedAppLockViewController *controller = session.lockViewController;
        if ([self isLockedOut] || ![self canPresentInSession:session controller:controller] ||
            controller.presentedViewController) return;
        [controller presentViewController:alert animated:YES completion:nil];
    });
}

- (void)showChangeTimeoutForSession:(ProtectedAppSceneSession *)session {
    if ([self isLockedOut] || ![self canPresentInSession:session controller:session.lockViewController]) return;
    UIAlertController *alert = [UIAlertController alertControllerWithTitle:@"修改超时 / Change Timeout"
                                                                   message:@"输入超时秒数（1至31536000）。\nEnter the timeout in seconds (1 to 31536000)."
                                                            preferredStyle:UIAlertControllerStyleAlert];
    [alert addTextFieldWithConfigurationHandler:^(UITextField *field) {
        NSString *placeholder = [NSString stringWithFormat:@"当前：%.0f秒 / Current: %.0f seconds", self.timeoutInterval, self.timeoutInterval];
        PAConfigureOpaqueAlertTextField(field, placeholder);
        field.keyboardType = UIKeyboardTypeNumberPad;
    }];
    [alert addAction:[UIAlertAction actionWithTitle:@"取消 / Cancel" style:UIAlertActionStyleCancel handler:nil]];
    __weak typeof(self) weakSelf = self;
    __weak typeof(session) weakSession = session;
    __weak UIAlertController *weakAlert = alert;
    [alert addAction:[UIAlertAction actionWithTitle:@"保存 / Save" style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *action) {
        ProtectedAppCoordinator *strongSelf = weakSelf;
        ProtectedAppSceneSession *strongSession = weakSession;
        UIAlertController *strongAlert = weakAlert;
        if (!strongSelf || !strongSession || !strongAlert || [strongSelf isLockedOut] ||
            ![strongSelf canPresentInSession:strongSession controller:strongSession.lockViewController]) return;
        NSTimeInterval value = [strongAlert.textFields.firstObject.text doubleValue];
        if (isfinite(value) && value >= 1.0 && value <= PAMaximumTimeout) {
            strongSelf.timeoutInterval = value;
            [NSUserDefaults.standardUserDefaults setDouble:value forKey:PATimeoutKey];
            [strongSelf showMessage:@"设置成功 / Success" message:@"超时时间已更新。\nThe timeout has been updated." session:strongSession];
        } else {
            [strongSelf showMessage:@"超时时间无效 / Invalid Timeout" message:@"请输入1至31536000之间的秒数。\nEnter a value between 1 and 31536000 seconds." session:strongSession];
        }
    }]];
    dispatch_async(dispatch_get_main_queue(), ^{
        ProtectedAppLockViewController *controller = session.lockViewController;
        if ([self isLockedOut] || ![self canPresentInSession:session controller:controller] ||
            controller.presentedViewController) return;
        [controller presentViewController:alert animated:YES completion:nil];
    });
}

- (void)showMessage:(NSString *)title message:(NSString *)message session:(ProtectedAppSceneSession *)session {
    dispatch_async(dispatch_get_main_queue(), ^{
        ProtectedAppLockViewController *controller = session.lockViewController;
        if (!controller) return;

        void (^presentMessage)(void) = ^{
            if ([self isLockedOut] || ![self canPresentInSession:session controller:controller] ||
                controller.presentedViewController) return;
            UIAlertController *alert = [UIAlertController alertControllerWithTitle:title
                                                                           message:message
                                                                    preferredStyle:UIAlertControllerStyleAlert];
            [alert addAction:[UIAlertAction actionWithTitle:@"确定 / OK" style:UIAlertActionStyleDefault handler:nil]];
            [controller presentViewController:alert animated:YES completion:nil];
        };

        UIViewController *presented = controller.presentedViewController;
        if (presented) {
            [presented dismissViewControllerAnimated:NO completion:presentMessage];
        } else {
            presentMessage();
        }
    });
}

@end
