#import <UIKit/UIKit.h>

@class ProtectedAppLockViewController;

@protocol ProtectedAppLockViewControllerDelegate <NSObject>
- (void)lockViewController:(ProtectedAppLockViewController *)controller didSubmitPasscode:(NSString *)passcode;
- (void)lockViewControllerDidRequestSettings:(ProtectedAppLockViewController *)controller;
@end

@interface ProtectedAppLockViewController : UIViewController
@property (nonatomic, weak) id<ProtectedAppLockViewControllerDelegate> delegate;
- (void)setPrivacyOnly:(BOOL)privacyOnly;
- (void)setLockoutUntil:(NSDate *)date;
- (void)showErrorMessage:(NSString *)message;
- (void)clearEntry;
- (void)stopCountdown;
@end

@interface ProtectedAppCoordinator : NSObject <ProtectedAppLockViewControllerDelegate>
+ (instancetype)sharedInstance;
+ (void)install;
- (void)handleApplicationWindow:(UIWindow *)window;
@end
