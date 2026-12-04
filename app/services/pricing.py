"""Static public pricing catalog, ready to be replaced by a pricing service later."""

PRICING_PLANS = (
    {"id": "EARLY_ACCESS", "name": "Teacher Early Access", "price": None, "currency": "INR", "max_students": 10, "limit": "Up to 10 active students per teacher", "display_order": 0, "highlight": "beta", "available": True, "invitation_only": True, "features": ["All core teaching tools", "Student and class management", "Beta feedback access"]},
    {"id": "FREE", "name": "Free Forever", "price": 0, "currency": "INR", "max_students": 5, "limit": "Up to 5 active students", "display_order": 1, "highlight": "free", "available": True, "features": ["Core teaching tools", "Student and class management", "Essential notifications"]},
    {"id": "STARTER", "name": "Starter", "price": 199, "currency": "INR", "max_students": 15, "limit": "Up to 15 active students", "display_order": 2, "highlight": "", "available": True, "features": ["Everything in Free", "More room to grow", "Basic reports"]},
    {"id": "GROWTH", "name": "Growth", "price": 399, "currency": "INR", "max_students": 30, "limit": "Up to 30 active students", "display_order": 3, "highlight": "recommended", "available": True, "features": ["Everything in Starter", "Advanced reports", "More administration tools"]},
    {"id": "PRO", "name": "Pro", "price": 699, "currency": "INR", "max_students": 60, "limit": "Up to 60 active students", "display_order": 4, "highlight": "", "available": True, "features": ["Everything in Growth", "Larger student capacity", "Advanced administration"]},
    {"id": "BUSINESS", "name": "Business", "price": 999, "currency": "INR", "max_students": 100, "limit": "Up to 100 active students", "display_order": 5, "highlight": "", "available": True, "features": ["Everything in Pro", "Up to 100 active students", "Priority planning access"]},
    {"id": "ENTERPRISE", "name": "Enterprise", "price": None, "currency": "INR", "max_students": None, "limit": "100+ active students", "display_order": 6, "highlight": "", "available": True, "features": ["Tailored capacity", "Dedicated institute planning", "Contact-led setup"]},
)

TEACHER_FEATURES = (
    ("Student management", "Yes", "Yes"),
    ("Class and batch scheduling", "Yes", "Yes"),
    ("Attendance tracking", "Yes", "Yes"),
    ("Assignment management", "Yes", "Yes"),
    ("Student profiles", "Yes", "Yes"),
    ("Class lifecycle notifications", "Yes", "Yes"),
    ("Email notifications", "Yes", "Yes"),
    ("Basic fee tracking", "Yes", "Yes"),
    ("Reports and analytics", "Basic", "Advanced"),
    ("Advanced administration", "Limited", "Yes"),
    ("Multiple teachers", "No", "Eligible plans"),
    ("Institute management", "No", "Separate plans"),
)

STUDENT_BENEFITS = (
    "Free access to all registered classes",
    "Free access to class schedules and attendance visibility",
    "Free assignment and teacher announcement notifications",
    "Free class cancellation and rescheduling notifications",
    "Free learning materials and learning history",
)

FAQS = (
    ("Are students charged anything?", "No. Students always get free access to their registered classes, learning materials and essential notifications."),
    ("Do parents need to pay?", "No. Parent access is free."),
    ("What does the free teacher plan include?", "Teachers can manage up to five active students for free."),
    ("Are the first five students free forever?", "Yes. The Free Forever plan includes up to five active students."),
    ("What happens when I exceed five students?", "You can choose a suitable paid plan to continue adding students."),
    ("What happens if I cancel my paid plan?", "Existing student information remains safe. Your account can return to the free tier, subject to its student limit and a reasonable transition period."),
    ("Can an institute use Classarit?", "Yes. Institutes can contact us for a suitable plan."),
    ("Do students receive email notifications?", "Yes. Essential class lifecycle notifications are free."),
)
