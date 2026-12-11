#import <UIKit/UIKit.h>
#import "ProtectedAppCore.h"

%ctor {
    @autoreleasepool {
        [ProtectedAppCoordinator install];
    }
}
