#import "ProtectedAppCore.h"
#import <QuartzCore/QuartzCore.h>
#import <math.h>

@interface ProtectedAppGlassButton : UIButton
@property (nonatomic, strong) UIVisualEffectView *materialView;
@property (nonatomic, strong) CAGradientLayer *sheenLayer;
@property (nonatomic, strong) CAShapeLayer *rimLayer;
@property (nonatomic, strong) UILabel *foregroundTitleLabel;
@property (nonatomic, strong) UIImageView *foregroundImageView;
@property (nonatomic, strong) NSLayoutConstraint *buttonWidthConstraint;
@property (nonatomic, strong) NSLayoutConstraint *buttonHeightConstraint;
- (instancetype)initWithTitle:(NSString *)title deleteButton:(BOOL)deleteButton;
- (void)animatePress;
- (void)restoreScale;
@end

@implementation ProtectedAppGlassButton

- (instancetype)initWithTitle:(NSString *)title deleteButton:(BOOL)deleteButton {
    self = [super initWithFrame:CGRectZero];
    if (!self) return nil;

    self.translatesAutoresizingMaskIntoConstraints = NO;
    self.backgroundColor = UIColor.clearColor;
    self.adjustsImageWhenHighlighted = NO;
    self.accessibilityTraits = UIAccessibilityTraitButton;
    self.layer.cornerRadius = 34.0;
    self.layer.masksToBounds = NO;
    self.layer.shadowColor = UIColor.blackColor.CGColor;
    self.layer.shadowOpacity = 0.24;
    self.layer.shadowRadius = 12.0;
    self.layer.shadowOffset = CGSizeMake(0, 5);

    UIVisualEffect *effect = nil;
    if (@available(iOS 26.0, *)) {
        UIGlassEffect *glass = [UIGlassEffect effectWithStyle:UIGlassEffectStyleRegular];
        glass.interactive = YES;
        glass.tintColor = [UIColor colorWithWhite:1.0 alpha:0.08];
        effect = glass;
    } else {
        effect = [UIBlurEffect effectWithStyle:UIBlurEffectStyleSystemMaterialDark];
    }

    self.materialView = [[UIVisualEffectView alloc] initWithEffect:effect];
    self.materialView.translatesAutoresizingMaskIntoConstraints = NO;
    self.materialView.userInteractionEnabled = NO;
    self.materialView.clipsToBounds = YES;
    self.materialView.layer.cornerRadius = 34.0;
    self.materialView.contentView.backgroundColor = [UIColor colorWithRed:0.015 green:0.025 blue:0.055 alpha:0.42];
    [self insertSubview:self.materialView atIndex:0];
    [NSLayoutConstraint activateConstraints:@[
        [self.materialView.leadingAnchor constraintEqualToAnchor:self.leadingAnchor],
        [self.materialView.trailingAnchor constraintEqualToAnchor:self.trailingAnchor],
        [self.materialView.topAnchor constraintEqualToAnchor:self.topAnchor],
        [self.materialView.bottomAnchor constraintEqualToAnchor:self.bottomAnchor]
    ]];

    self.sheenLayer = [CAGradientLayer layer];
    self.sheenLayer.colors = @[
        (id)[UIColor colorWithWhite:1.0 alpha:0.18].CGColor,
        (id)[UIColor colorWithWhite:1.0 alpha:0.035].CGColor,
        (id)[UIColor colorWithWhite:1.0 alpha:0.015].CGColor
    ];
    self.sheenLayer.locations = @[@0.0, @0.48, @1.0];
    [self.materialView.contentView.layer addSublayer:self.sheenLayer];

    self.rimLayer = [CAShapeLayer layer];
    self.rimLayer.fillColor = UIColor.clearColor.CGColor;
    self.rimLayer.strokeColor = [UIColor colorWithWhite:1.0 alpha:0.30].CGColor;
    self.rimLayer.lineWidth = 0.8;
    [self.materialView.contentView.layer addSublayer:self.rimLayer];

    UIColor *foregroundColor = [UIColor colorWithWhite:1.0 alpha:1.0];
    self.foregroundTitleLabel = [[UILabel alloc] initWithFrame:CGRectZero];
    self.foregroundTitleLabel.translatesAutoresizingMaskIntoConstraints = NO;
    self.foregroundTitleLabel.textColor = foregroundColor;
    self.foregroundTitleLabel.textAlignment = NSTextAlignmentCenter;
    self.foregroundTitleLabel.backgroundColor = UIColor.clearColor;
    self.foregroundTitleLabel.userInteractionEnabled = NO;
    self.foregroundTitleLabel.isAccessibilityElement = NO;

    if (deleteButton) {
        UIImage *image = [UIImage systemImageNamed:@"delete.left"];
        if (image) {
            self.foregroundImageView = [[UIImageView alloc] initWithImage:[image imageWithRenderingMode:UIImageRenderingModeAlwaysTemplate]];
            self.foregroundImageView.translatesAutoresizingMaskIntoConstraints = NO;
            self.foregroundImageView.tintColor = foregroundColor;
            self.foregroundImageView.contentMode = UIViewContentModeScaleAspectFit;
            self.foregroundImageView.userInteractionEnabled = NO;
            self.foregroundImageView.isAccessibilityElement = NO;
            [self addSubview:self.foregroundImageView];
            [NSLayoutConstraint activateConstraints:@[
                [self.foregroundImageView.centerXAnchor constraintEqualToAnchor:self.centerXAnchor],
                [self.foregroundImageView.centerYAnchor constraintEqualToAnchor:self.centerYAnchor],
                [self.foregroundImageView.widthAnchor constraintEqualToConstant:25.0],
                [self.foregroundImageView.heightAnchor constraintEqualToConstant:23.0]
            ]];
        } else {
            [self setTitle:@"⌫" forState:UIControlStateNormal];
            self.foregroundTitleLabel.text = @"⌫";
        }
        self.accessibilityLabel = @"Delete";
        self.foregroundTitleLabel.font = [UIFont systemFontOfSize:23 weight:UIFontWeightRegular];
        self.accessibilityIdentifier = @"delete";
    } else {
        [self setTitle:title forState:UIControlStateNormal];
        self.accessibilityLabel = title;
        self.foregroundTitleLabel.text = title;
        self.foregroundTitleLabel.font = [UIFont systemFontOfSize:25 weight:UIFontWeightSemibold];
    }

    if (self.foregroundTitleLabel.text.length > 0) {
        [self addSubview:self.foregroundTitleLabel];
        [NSLayoutConstraint activateConstraints:@[
            [self.foregroundTitleLabel.centerXAnchor constraintEqualToAnchor:self.centerXAnchor],
            [self.foregroundTitleLabel.centerYAnchor constraintEqualToAnchor:self.centerYAnchor]
        ]];
    }

    // Keep UIButton's internal title/image renderers out of the glass hierarchy.
    // The accessible/current title remains on UIButton for existing input handling.
    UIColor *clear = UIColor.clearColor;
    for (NSNumber *state in @[@(UIControlStateNormal), @(UIControlStateHighlighted),
                              @(UIControlStateDisabled), @(UIControlStateSelected)]) {
        [self setTitleColor:clear forState:(UIControlState)state.unsignedIntegerValue];
    }

    self.buttonWidthConstraint = [self.widthAnchor constraintEqualToConstant:68.0];
    self.buttonHeightConstraint = [self.heightAnchor constraintEqualToConstant:68.0];
    [NSLayoutConstraint activateConstraints:@[self.buttonWidthConstraint, self.buttonHeightConstraint]];
    return self;
}

- (void)layoutSubviews {
    [super layoutSubviews];
    self.layer.cornerRadius = CGRectGetHeight(self.bounds) * 0.5;
    self.materialView.layer.cornerRadius = self.layer.cornerRadius;
    self.sheenLayer.frame = self.materialView.contentView.bounds;
    self.rimLayer.frame = self.materialView.contentView.bounds;
    self.rimLayer.path = [UIBezierPath bezierPathWithRoundedRect:self.rimLayer.bounds
                                                    cornerRadius:self.layer.cornerRadius].CGPath;
    self.layer.shadowPath = [UIBezierPath bezierPathWithRoundedRect:self.bounds
                                                       cornerRadius:self.layer.cornerRadius].CGPath;
}

- (void)animatePress {
    [UIView animateWithDuration:0.10 delay:0
                        options:(UIViewAnimationOptionBeginFromCurrentState | UIViewAnimationOptionAllowUserInteraction)
                     animations:^{
        self.transform = CGAffineTransformMakeScale(0.92, 0.92);
        self.layer.shadowOpacity = 0.12;
        self.layer.shadowRadius = 5.0;
        self.layer.shadowOffset = CGSizeMake(0, 2);
        self.materialView.alpha = 0.78;
        self.sheenLayer.opacity = 0.48;
        self.rimLayer.strokeColor = [UIColor colorWithWhite:1.0 alpha:0.50].CGColor;
        self.foregroundTitleLabel.alpha = 0.82;
        self.foregroundImageView.alpha = 0.82;
    } completion:nil];
}

- (void)restoreScale {
    [UIView animateWithDuration:0.28 delay:0
         usingSpringWithDamping:0.58 initialSpringVelocity:0.32
                        options:(UIViewAnimationOptionBeginFromCurrentState | UIViewAnimationOptionAllowUserInteraction)
                     animations:^{
        self.transform = CGAffineTransformIdentity;
        self.layer.shadowOpacity = 0.24;
        self.layer.shadowRadius = 12.0;
        self.layer.shadowOffset = CGSizeMake(0, 5);
        self.materialView.alpha = 1.0;
        self.sheenLayer.opacity = 1.0;
        self.rimLayer.strokeColor = [UIColor colorWithWhite:1.0 alpha:0.30].CGColor;
        self.foregroundTitleLabel.alpha = 1.0;
        self.foregroundImageView.alpha = 1.0;
    } completion:nil];
}
@end

@interface ProtectedAppLockViewController ()
@property (nonatomic, strong) CAGradientLayer *backgroundLayer;
@property (nonatomic, strong) CAGradientLayer *blueGlowLayer;
@property (nonatomic, strong) CAGradientLayer *violetGlowLayer;
@property (nonatomic, strong) UIScrollView *contentScrollView;
@property (nonatomic, strong) UIStackView *contentStack;
@property (nonatomic, strong) NSLayoutConstraint *contentTopConstraint;
@property (nonatomic, strong) UILabel *titleLabel;
@property (nonatomic, strong) UILabel *statusLabel;
@property (nonatomic, strong) UILabel *hintLabel;
@property (nonatomic, strong) UIStackView *dotStack;
@property (nonatomic, strong) UIView *keypadContainerView;
@property (nonatomic, strong) UIImpactFeedbackGenerator *keyFeedbackGenerator;
@property (nonatomic, strong) NSMutableArray<UIView *> *dots;
@property (nonatomic, strong) NSMutableArray<ProtectedAppGlassButton *> *keyButtons;
@property (nonatomic, strong) NSMutableArray<NSLayoutConstraint *> *buttonSizeConstraints;
@property (nonatomic, strong) NSMutableString *enteredCode;
@property (nonatomic, strong) NSDate *lockoutDate;
@property (nonatomic, strong) NSTimer *countdownTimer;
@property (nonatomic, assign) BOOL privacyOnly;
@property (nonatomic, assign) NSUInteger submissionGeneration;
@end

@implementation ProtectedAppLockViewController

- (UIStatusBarStyle)preferredStatusBarStyle {
    return UIStatusBarStyleLightContent;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.enteredCode = [NSMutableString string];
    self.dots = [NSMutableArray array];
    self.keyButtons = [NSMutableArray array];
    self.buttonSizeConstraints = [NSMutableArray array];
    self.keyFeedbackGenerator = [[UIImpactFeedbackGenerator alloc] initWithStyle:UIImpactFeedbackStyleLight];
    [self.keyFeedbackGenerator prepare];

    self.view.backgroundColor = [UIColor colorWithRed:0.025 green:0.035 blue:0.075 alpha:1.0];
    [self buildBackground];
    [self buildInterface];
    [self setPrivacyOnly:self.privacyOnly];
    [self setLockoutUntil:self.lockoutDate];

    UITapGestureRecognizer *settingsGesture =
        [[UITapGestureRecognizer alloc] initWithTarget:self action:@selector(settingsGestureRecognized:)];
    settingsGesture.numberOfTapsRequired = 2;
    settingsGesture.numberOfTouchesRequired = 3;
    settingsGesture.cancelsTouchesInView = NO;
    [self.view addGestureRecognizer:settingsGesture];
}

- (void)buildBackground {
    self.backgroundLayer = [CAGradientLayer layer];
    self.backgroundLayer.colors = @[
        (id)[UIColor colorWithRed:0.035 green:0.055 blue:0.115 alpha:1.0].CGColor,
        (id)[UIColor colorWithRed:0.055 green:0.075 blue:0.145 alpha:1.0].CGColor,
        (id)[UIColor colorWithRed:0.018 green:0.025 blue:0.060 alpha:1.0].CGColor
    ];
    self.backgroundLayer.locations = @[@0.0, @0.55, @1.0];
    self.backgroundLayer.startPoint = CGPointMake(0.15, 0.0);
    self.backgroundLayer.endPoint = CGPointMake(0.85, 1.0);
    [self.view.layer addSublayer:self.backgroundLayer];

    self.blueGlowLayer = [CAGradientLayer layer];
    self.blueGlowLayer.type = kCAGradientLayerRadial;
    self.blueGlowLayer.colors = @[
        (id)[UIColor colorWithRed:0.18 green:0.42 blue:0.95 alpha:0.20].CGColor,
        (id)[UIColor colorWithRed:0.12 green:0.28 blue:0.72 alpha:0.0].CGColor
    ];
    self.blueGlowLayer.startPoint = CGPointMake(0.5, 0.5);
    self.blueGlowLayer.endPoint = CGPointMake(1.0, 1.0);
    [self.view.layer addSublayer:self.blueGlowLayer];

    self.violetGlowLayer = [CAGradientLayer layer];
    self.violetGlowLayer.type = kCAGradientLayerRadial;
    self.violetGlowLayer.colors = @[
        (id)[UIColor colorWithRed:0.48 green:0.25 blue:0.88 alpha:0.16].CGColor,
        (id)[UIColor colorWithRed:0.32 green:0.16 blue:0.72 alpha:0.0].CGColor
    ];
    self.violetGlowLayer.startPoint = CGPointMake(0.5, 0.5);
    self.violetGlowLayer.endPoint = CGPointMake(1.0, 1.0);
    [self.view.layer addSublayer:self.violetGlowLayer];
}

- (void)setBilingualChineseText:(NSString *)chinese
                         englishText:(NSString *)english
                           onLabel:(UILabel *)label
                      chineseFont:(UIFont *)chineseFont
                       englishFont:(UIFont *)englishFont
                     chineseColor:(UIColor *)chineseColor
                      englishColor:(UIColor *)englishColor {
    NSString *combined = [NSString stringWithFormat:@"%@\n%@", chinese, english];
    NSMutableParagraphStyle *paragraphStyle = [[NSMutableParagraphStyle alloc] init];
    paragraphStyle.alignment = NSTextAlignmentCenter;
    paragraphStyle.lineSpacing = 1.0;
    paragraphStyle.lineBreakMode = NSLineBreakByWordWrapping;

    NSMutableAttributedString *attributed = [[NSMutableAttributedString alloc] initWithString:combined];
    [attributed addAttribute:NSParagraphStyleAttributeName
                       value:paragraphStyle
                       range:NSMakeRange(0, attributed.length)];
    NSRange chineseRange = NSMakeRange(0, chinese.length);
    NSRange englishRange = NSMakeRange(chinese.length + 1, english.length);
    [attributed addAttributes:@{
        NSFontAttributeName: chineseFont,
        NSForegroundColorAttributeName: chineseColor
    } range:chineseRange];
    [attributed addAttributes:@{
        NSFontAttributeName: englishFont,
        NSForegroundColorAttributeName: englishColor
    } range:englishRange];

    label.attributedText = attributed;
    label.textAlignment = NSTextAlignmentCenter;
    label.numberOfLines = 0;
    label.lineBreakMode = NSLineBreakByWordWrapping;
}


- (void)setInlineBilingualChineseText:(NSString *)chinese
                          englishText:(NSString *)english
                              onLabel:(UILabel *)label
                         chineseFont:(UIFont *)chineseFont
                          englishFont:(UIFont *)englishFont
                        chineseColor:(UIColor *)chineseColor
                         englishColor:(UIColor *)englishColor {
    NSString *combined = [NSString stringWithFormat:@"%@  %@", chinese, english];
    NSMutableParagraphStyle *paragraphStyle = [[NSMutableParagraphStyle alloc] init];
    paragraphStyle.alignment = NSTextAlignmentCenter;
    paragraphStyle.lineBreakMode = NSLineBreakByTruncatingTail;

    NSMutableAttributedString *attributed = [[NSMutableAttributedString alloc] initWithString:combined];
    [attributed addAttribute:NSParagraphStyleAttributeName
                       value:paragraphStyle
                       range:NSMakeRange(0, attributed.length)];
    NSRange chineseRange = NSMakeRange(0, chinese.length);
    NSRange englishRange = NSMakeRange(chinese.length + 2, english.length);
    [attributed addAttributes:@{
        NSFontAttributeName: chineseFont,
        NSForegroundColorAttributeName: chineseColor
    } range:chineseRange];
    [attributed addAttributes:@{
        NSFontAttributeName: englishFont,
        NSForegroundColorAttributeName: englishColor
    } range:englishRange];

    label.attributedText = attributed;
    label.textAlignment = NSTextAlignmentCenter;
    label.numberOfLines = 1;
    label.lineBreakMode = NSLineBreakByTruncatingTail;
    label.adjustsFontSizeToFitWidth = YES;
    label.minimumScaleFactor = 0.85;
    label.baselineAdjustment = UIBaselineAdjustmentAlignCenters;
}

- (void)buildInterface {
    self.contentScrollView = [[UIScrollView alloc] initWithFrame:CGRectZero];
    self.contentScrollView.translatesAutoresizingMaskIntoConstraints = NO;
    self.contentScrollView.showsVerticalScrollIndicator = NO;
    self.contentScrollView.alwaysBounceVertical = YES;
    self.contentScrollView.keyboardDismissMode = UIScrollViewKeyboardDismissModeNone;
    [self.view addSubview:self.contentScrollView];

    UILayoutGuide *safe = self.view.safeAreaLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[
        [self.contentScrollView.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [self.contentScrollView.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor],
        [self.contentScrollView.topAnchor constraintEqualToAnchor:safe.topAnchor],
        [self.contentScrollView.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [self.contentScrollView.contentLayoutGuide.widthAnchor constraintEqualToAnchor:self.contentScrollView.frameLayoutGuide.widthAnchor]
    ]];

    self.contentStack = [[UIStackView alloc] init];
    self.contentStack.axis = UILayoutConstraintAxisVertical;
    self.contentStack.alignment = UIStackViewAlignmentCenter;
    self.contentStack.distribution = UIStackViewDistributionEqualSpacing;
    self.contentStack.spacing = 15.0;
    self.contentStack.translatesAutoresizingMaskIntoConstraints = NO;
    [self.contentScrollView addSubview:self.contentStack];

    self.titleLabel = [[UILabel alloc] init];
    [self setBilingualChineseText:@"输入密码解锁以继续"
                       englishText:@"Enter Passcode to Unlock"
                           onLabel:self.titleLabel
                      chineseFont:[UIFont systemFontOfSize:27 weight:UIFontWeightSemibold]
                       englishFont:[UIFont systemFontOfSize:11 weight:UIFontWeightRegular]
                     chineseColor:[UIColor colorWithWhite:1.0 alpha:0.98]
                      englishColor:[UIColor colorWithWhite:1.0 alpha:0.58]];
    self.titleLabel.numberOfLines = 2;
    self.titleLabel.lineBreakMode = NSLineBreakByClipping;
    NSMutableAttributedString *promptText = [self.titleLabel.attributedText mutableCopy];
    NSMutableParagraphStyle *promptParagraphStyle = [[NSMutableParagraphStyle alloc] init];
    promptParagraphStyle.alignment = NSTextAlignmentCenter;
    promptParagraphStyle.lineBreakMode = NSLineBreakByClipping;
    [promptText addAttribute:NSParagraphStyleAttributeName
                       value:promptParagraphStyle
                       range:NSMakeRange(0, promptText.length)];
    self.titleLabel.attributedText = promptText;
    [self.contentStack addArrangedSubview:self.titleLabel];
    [self.titleLabel.widthAnchor constraintEqualToAnchor:self.contentStack.widthAnchor].active = YES;

    self.statusLabel = [[UILabel alloc] init];
    self.statusLabel.hidden = YES;
    [self.contentStack addArrangedSubview:self.statusLabel];

    self.dotStack = [[UIStackView alloc] init];
    self.dotStack.axis = UILayoutConstraintAxisHorizontal;
    self.dotStack.alignment = UIStackViewAlignmentCenter;
    self.dotStack.distribution = UIStackViewDistributionEqualSpacing;
    self.dotStack.spacing = 18.0;
    for (NSInteger index = 0; index < 4; index++) {
        UIView *dot = [[UIView alloc] init];
        dot.translatesAutoresizingMaskIntoConstraints = NO;
        dot.layer.cornerRadius = 6.0;
        dot.layer.borderWidth = 1.2;
        dot.layer.borderColor = [UIColor colorWithWhite:1.0 alpha:0.72].CGColor;
        dot.backgroundColor = UIColor.clearColor;
        [NSLayoutConstraint activateConstraints:@[
            [dot.widthAnchor constraintEqualToConstant:12.0],
            [dot.heightAnchor constraintEqualToConstant:12.0]
        ]];
        [self.dotStack addArrangedSubview:dot];
        [self.dots addObject:dot];
    }
    [self.contentStack addArrangedSubview:self.dotStack];

    UIStackView *grid = [[UIStackView alloc] init];
    grid.translatesAutoresizingMaskIntoConstraints = NO;
    grid.axis = UILayoutConstraintAxisVertical;
    grid.alignment = UIStackViewAlignmentCenter;
    grid.distribution = UIStackViewDistributionEqualSpacing;
    grid.spacing = 10.0;

    NSArray<NSArray<NSString *> *> *rows = @[
        @[@"1", @"2", @"3"],
        @[@"4", @"5", @"6"],
        @[@"7", @"8", @"9"]
    ];
    for (NSArray<NSString *> *rowTitles in rows) {
        [grid addArrangedSubview:[self keypadRowWithTitles:rowTitles]];
    }

    UIStackView *lastRow = [[UIStackView alloc] init];
    lastRow.axis = UILayoutConstraintAxisHorizontal;
    lastRow.alignment = UIStackViewAlignmentCenter;
    lastRow.distribution = UIStackViewDistributionEqualSpacing;
    lastRow.spacing = 12.0;
    UIView *spacer = [[UIView alloc] init];
    spacer.translatesAutoresizingMaskIntoConstraints = NO;
    NSLayoutConstraint *spacerWidth = [spacer.widthAnchor constraintEqualToConstant:68.0];
    NSLayoutConstraint *spacerHeight = [spacer.heightAnchor constraintEqualToConstant:68.0];
    spacerWidth.active = YES;
    spacerHeight.active = YES;
    [self.buttonSizeConstraints addObject:spacerWidth];
    [self.buttonSizeConstraints addObject:spacerHeight];
    [lastRow addArrangedSubview:spacer];
    [lastRow addArrangedSubview:[self makeKeyButton:@"0" deleteButton:NO]];
    [lastRow addArrangedSubview:[self makeKeyButton:nil deleteButton:YES]];
    [grid addArrangedSubview:lastRow];

    // Use a plain layout container so keypad visibility does not depend on the
    // outer glass-container renderer. Individual buttons retain their own
    // Liquid Glass or system-material effects.
    self.keypadContainerView = [[UIView alloc] initWithFrame:CGRectZero];
    self.keypadContainerView.translatesAutoresizingMaskIntoConstraints = NO;
    self.keypadContainerView.backgroundColor = UIColor.clearColor;
    [self.keypadContainerView addSubview:grid];
    [NSLayoutConstraint activateConstraints:@[
        [grid.leadingAnchor constraintEqualToAnchor:self.keypadContainerView.leadingAnchor],
        [grid.trailingAnchor constraintEqualToAnchor:self.keypadContainerView.trailingAnchor],
        [grid.topAnchor constraintEqualToAnchor:self.keypadContainerView.topAnchor],
        [grid.bottomAnchor constraintEqualToAnchor:self.keypadContainerView.bottomAnchor],
        [self.keypadContainerView.widthAnchor constraintEqualToAnchor:grid.widthAnchor],
        [self.keypadContainerView.heightAnchor constraintEqualToAnchor:grid.heightAnchor]
    ]];
    [self.contentStack addArrangedSubview:self.keypadContainerView];

    self.hintLabel = [[UILabel alloc] init];
    [self setBilingualChineseText:@"三指双击打开设置"
                      englishText:@"Three-finger double-tap for settings"
                          onLabel:self.hintLabel
                     chineseFont:[UIFont systemFontOfSize:11 weight:UIFontWeightRegular]
                      englishFont:[UIFont systemFontOfSize:9 weight:UIFontWeightRegular]
                    chineseColor:[UIColor colorWithWhite:1.0 alpha:0.48]
                     englishColor:[UIColor colorWithWhite:1.0 alpha:0.28]];
    [self.contentStack addArrangedSubview:self.hintLabel];
    [self.hintLabel.widthAnchor constraintEqualToAnchor:self.contentStack.widthAnchor].active = YES;

    self.contentTopConstraint = [self.contentStack.topAnchor constraintEqualToAnchor:self.contentScrollView.contentLayoutGuide.topAnchor constant:12.0];
    [NSLayoutConstraint activateConstraints:@[
        [self.contentStack.centerXAnchor constraintEqualToAnchor:self.contentScrollView.frameLayoutGuide.centerXAnchor],
        [self.contentStack.widthAnchor constraintLessThanOrEqualToConstant:360.0],
        [self.contentStack.widthAnchor constraintLessThanOrEqualToAnchor:self.contentScrollView.frameLayoutGuide.widthAnchor constant:-36.0],
        self.contentTopConstraint,
        [self.contentStack.bottomAnchor constraintEqualToAnchor:self.contentScrollView.contentLayoutGuide.bottomAnchor constant:-12.0]
    ]];
}

- (UIStackView *)keypadRowWithTitles:(NSArray<NSString *> *)titles {
    UIStackView *row = [[UIStackView alloc] init];
    row.axis = UILayoutConstraintAxisHorizontal;
    row.alignment = UIStackViewAlignmentCenter;
    row.distribution = UIStackViewDistributionEqualSpacing;
    row.spacing = 12.0;
    for (NSString *title in titles) [row addArrangedSubview:[self makeKeyButton:title deleteButton:NO]];
    return row;
}

- (ProtectedAppGlassButton *)makeKeyButton:(NSString *)title deleteButton:(BOOL)deleteButton {
    ProtectedAppGlassButton *button = [[ProtectedAppGlassButton alloc] initWithTitle:title deleteButton:deleteButton];
    [button addTarget:self action:@selector(keyButtonTouchDown:) forControlEvents:UIControlEventTouchDown];
    [button addTarget:self action:@selector(keyButtonTouchEnded:) forControlEvents:(UIControlEventTouchUpInside | UIControlEventTouchUpOutside | UIControlEventTouchCancel)];
    [button addTarget:self action:@selector(keyButtonTapped:) forControlEvents:UIControlEventTouchUpInside];
    [self.keyButtons addObject:button];
    [self.buttonSizeConstraints addObject:button.buttonWidthConstraint];
    [self.buttonSizeConstraints addObject:button.buttonHeightConstraint];
    return button;
}

- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    self.backgroundLayer.frame = self.view.bounds;
    CGFloat width = CGRectGetWidth(self.view.bounds);
    CGFloat height = CGRectGetHeight(self.view.safeAreaLayoutGuide.layoutFrame);
    self.contentStack.spacing = height < 380.0 ? 8.0 : (height < 480.0 ? 11.0 : 15.0);
    CGFloat dimension = MIN(72.0, MAX(38.0, floor((height - 210.0) / 4.0 - 10.0)));
    CGFloat availableButtonWidth = floor((width - 60.0) / 3.0) - 8.0;
    dimension = MIN(dimension, availableButtonWidth);
    dimension = MAX(38.0, dimension);

    for (NSLayoutConstraint *constraint in self.buttonSizeConstraints) {
        constraint.constant = dimension;
    }

    [self.contentStack layoutIfNeeded];
    CGSize fittingSize = [self.contentStack systemLayoutSizeFittingSize:UILayoutFittingCompressedSize];
    CGFloat centeredTopInset = MAX(12.0, floor((height - fittingSize.height) * 0.5));
    self.contentTopConstraint.constant = centeredTopInset;
    self.blueGlowLayer.frame = CGRectMake(-width * 0.18, -height * 0.08, width * 0.95, height * 0.68);
    self.violetGlowLayer.frame = CGRectMake(width * 0.28, height * 0.42, width * 0.9, height * 0.72);
}

- (void)keyButtonTouchDown:(ProtectedAppGlassButton *)sender {
    if (self.lockoutDate && [self.lockoutDate timeIntervalSinceNow] > 0) return;
    [sender animatePress];
    [self.keyFeedbackGenerator impactOccurred];
    [self.keyFeedbackGenerator prepare];
}

- (void)keyButtonTouchEnded:(ProtectedAppGlassButton *)sender {
    [sender restoreScale];
}

- (void)keyButtonTapped:(ProtectedAppGlassButton *)sender {
    if (self.lockoutDate && [self.lockoutDate timeIntervalSinceNow] > 0) return;

    if ([sender.accessibilityIdentifier isEqualToString:@"delete"]) {
        if (self.enteredCode.length > 0) [self.enteredCode deleteCharactersInRange:NSMakeRange(self.enteredCode.length - 1, 1)];
        [self updateDots];
        return;
    }

    NSString *digit = sender.currentTitle;
    if (digit.length != 1 || self.enteredCode.length >= 4) return;
    [self.enteredCode appendString:digit];
    [self updateDots];

    if (self.enteredCode.length == 4) {
        [self setKeypadEnabled:NO];
        NSString *submitted = [self.enteredCode copy];
        NSUInteger generation = ++self.submissionGeneration;
        __weak typeof(self) weakSelf = self;
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.16 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
            ProtectedAppLockViewController *strongSelf = weakSelf;
            if (!strongSelf || strongSelf.submissionGeneration != generation ||
                ![strongSelf.enteredCode isEqualToString:submitted]) return;
            [strongSelf.delegate lockViewController:strongSelf didSubmitPasscode:submitted];
        });
    }
}

- (void)updateDots {
    for (NSUInteger index = 0; index < self.dots.count; index++) {
        UIView *dot = self.dots[index];
        BOOL filled = index < self.enteredCode.length;
        dot.backgroundColor = filled ? [UIColor colorWithWhite:1.0 alpha:0.96] : UIColor.clearColor;
        dot.layer.borderColor = [UIColor colorWithWhite:1.0 alpha:(filled ? 0.95 : 0.62)].CGColor;
    }
}

- (void)setKeypadEnabled:(BOOL)enabled {
    for (UIButton *button in self.keyButtons) button.enabled = enabled;
    // Keep UIVisualEffectView ancestors fully opaque; disabling controls is enough.
}

- (void)clearEntry {
    self.submissionGeneration++;
    [self.enteredCode setString:@""];
    [self updateDots];
    [self setKeypadEnabled:!(self.lockoutDate && [self.lockoutDate timeIntervalSinceNow] > 0)];
}

- (void)showErrorMessage:(NSString *)message {
    [self clearEntry];
    self.statusLabel.hidden = NO;
    NSString *chineseMessage = [message isEqualToString:@"Incorrect passcode"] ? @"密码错误" : @"验证失败";
    UIColor *errorColor = [UIColor colorWithRed:1.0 green:0.52 blue:0.56 alpha:0.95];
    [self setBilingualChineseText:chineseMessage
                      englishText:message
                          onLabel:self.statusLabel
                     chineseFont:[UIFont systemFontOfSize:14 weight:UIFontWeightMedium]
                      englishFont:[UIFont systemFontOfSize:10 weight:UIFontWeightRegular]
                    chineseColor:errorColor
                     englishColor:[errorColor colorWithAlphaComponent:0.78]];
    self.statusLabel.textColor = errorColor;
    CAKeyframeAnimation *shake = [CAKeyframeAnimation animationWithKeyPath:@"transform.translation.x"];
    shake.values = @[@0, @-8, @7, @-5, @4, @0];
    shake.duration = 0.34;
    [self.contentStack.layer addAnimation:shake forKey:@"ProtectedAppShake"];
}

- (void)setPrivacyOnly:(BOOL)privacyOnly {
    _privacyOnly = privacyOnly;
    if (!self.isViewLoaded) return;
    self.contentStack.hidden = privacyOnly;
    self.view.accessibilityElementsHidden = privacyOnly;
}

- (void)setLockoutUntil:(NSDate *)date {
    self.lockoutDate = date;
    if (!self.isViewLoaded) return;
    [self updateLockoutCountdown];
    if (date && [date timeIntervalSinceNow] > 0 && !self.countdownTimer) {
        __weak typeof(self) weakSelf = self;
        self.countdownTimer = [NSTimer scheduledTimerWithTimeInterval:1.0 repeats:YES block:^(__unused NSTimer *timer) {
            [weakSelf updateLockoutCountdown];
        }];
    } else if (!date || [date timeIntervalSinceNow] <= 0) {
        [self stopCountdown];
    }
}

- (void)updateLockoutCountdown {
    NSTimeInterval remaining = [self.lockoutDate timeIntervalSinceNow];
    if (self.lockoutDate && remaining > 0) {
        self.statusLabel.hidden = NO;
        NSInteger seconds = (NSInteger)ceil(remaining);
        NSInteger minutesPart = seconds / 60;
        NSInteger secondsPart = seconds % 60;
        NSString *countdown = [NSString stringWithFormat:@"%02ld:%02ld", (long)minutesPart, (long)secondsPart];
        UIColor *lockoutColor = [UIColor colorWithRed:1.0 green:0.70 blue:0.48 alpha:0.95];
        [self setBilingualChineseText:[NSString stringWithFormat:@"尝试次数过多，请在 %@ 后重试", countdown]
                          englishText:[NSString stringWithFormat:@"Too many attempts · Retry in %@", countdown]
                              onLabel:self.statusLabel
                         chineseFont:[UIFont systemFontOfSize:13 weight:UIFontWeightMedium]
                          englishFont:[UIFont systemFontOfSize:9 weight:UIFontWeightRegular]
                        chineseColor:lockoutColor
                         englishColor:[lockoutColor colorWithAlphaComponent:0.78]];
        self.statusLabel.textColor = lockoutColor;
        [self setKeypadEnabled:NO];
    } else {
        self.lockoutDate = nil;
        self.statusLabel.hidden = YES;
        [self setKeypadEnabled:YES];
        [self stopCountdown];
    }
}

- (void)stopCountdown {
    [self.countdownTimer invalidate];
    self.countdownTimer = nil;
}

- (void)settingsGestureRecognized:(UITapGestureRecognizer *)gesture {
    if (gesture.state == UIGestureRecognizerStateRecognized) {
        [self.delegate lockViewControllerDidRequestSettings:self];
    }
}

@end
