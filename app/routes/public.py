from fastapi import APIRouter, Request
from ..views import templates
from ..auth.settings import get_settings
from ..services.product_settings import all_settings
from ..services.content import terms_context
from ..services.pricing import FAQS, PRICING_PLANS, STUDENT_BENEFITS, TEACHER_FEATURES

router = APIRouter()

AUDIENCES = {
    'organizations': {
        'slug': 'organizations', 'kind': 'organization', 'icon': 'workspaces',
        'title': 'For organization owners', 'label': 'FOR ORGANIZATIONS',
        'summary': 'Run multiple programs and people from one central place.',
        'description': 'Bring your programs, team, students, and schedules together in one workspace. From music and dance to sports, languages, and academic classes, organize the work behind every kind of learning.',
        'image': '/static/character-organization-group-cutout.png',
        'home_bullets': [
            'Create workspaces for different programs and class types.',
            'Manage access for admins, operators, teachers, and students.',
            'Coordinate classes, events, schedules, and enrollments.',
            'See what is happening across your workspace dashboards.',
        ],
        'sections': [
            {'title': 'Keep every program organized', 'description': 'Set up one workspace for your organization and bring different subjects or programs under it.', 'points': ['Run piano, dance, sports, language, STEM, and other programs.', 'Keep classes and their people connected to the right program.', 'Use a shared workspace instead of scattered lists and calendars.']},
            {'title': 'Give your team the right access', 'description': 'Coordinate the people who run and attend your classes.', 'points': ['Add admins and operators to help manage the organization.', 'Connect teachers with the classes they teach.', 'Manage student profiles and class participation.']},
            {'title': 'See schedules and activity together', 'description': 'Plan upcoming sessions and get a clearer view of day-to-day activity.', 'points': ['Coordinate classes and events across programs.', 'Review workspace dashboards and upcoming schedules.', 'Keep learning materials and class updates close to the people who need them.']},
        ],
    },
    'teachers': {
        'slug': 'teachers', 'kind': 'teacher', 'icon': 'teachers',
        'title': 'For independent teachers', 'label': 'FOR TEACHERS',
        'summary': 'Everything you need to run your teaching from one place.',
        'description': 'Spend less time keeping track of class details and more time teaching. Organize students, sessions, learning materials, and payment records in a workspace that fits the way you teach.',
        'image': '/static/character-teacher.png',
        'home_bullets': [
            'Manage your students, classes, and teaching workspace.',
            'Publish program or per-class pricing for students to review.',
            'Schedule sessions and keep attendance organized.',
            'Share assignments and record offline payments.',
        ],
        'sections': [
            {'title': 'Manage your students and classes', 'description': 'Keep your roster and the classes you teach organized in one place.', 'points': ['Create classes for music, dance, tutoring, sports, and more.', 'Share class details and pricing with prospective students.', 'Review and respond to requests to join your classes.']},
            {'title': 'Plan lessons and keep everyone in sync', 'description': 'Make it easier to manage the practical details around each lesson.', 'points': ['Schedule one-time or recurring sessions.', 'Track attendance and keep an eye on upcoming classes.', 'Share assignments and learning materials with students.']},
            {'title': 'Keep payment records with class details', 'description': 'Record offline payments so class-related transactions are easy to review.', 'points': ['Add the payment date and transaction number.', 'Associate a payment with the student and class or event.', 'Keep a clear record for future reconciliation.']},
        ],
    },
    'students': {
        'slug': 'students', 'kind': 'student', 'icon': 'students',
        'title': 'For students', 'label': 'FOR STUDENTS',
        'summary': 'Find classes, stay organized, and keep learning.',
        'description': 'Keep your learning life in one place. Explore classes across different subjects and activities, request to join, and stay connected to schedules, assignments, and learning materials.',
        'image': None,
        'home_bullets': [
            'Discover classes and send a request to join.',
            'See your approved classes and upcoming schedules.',
            'Review assignments and learning materials online.',
            'Stay updated on class changes and requests.',
        ],
        'sections': [
            {'title': 'Explore classes that interest you', 'description': 'Learning can happen in many ways, from academic tutoring to music, dance, and sports.', 'points': ['Browse classes published by teachers and organizations.', 'Review class details and listed pricing.', 'Request to join and wait for the teacher to approve.']},
            {'title': 'Keep track of your learning', 'description': 'See the class information you need without searching across messages and calendars.', 'points': ['View your approved classes and upcoming sessions.', 'Check schedules and class updates.', 'Open assignments and shared learning materials.']},
            {'title': 'Stay connected with your teachers', 'description': 'Know when your class plans change and keep your requests easy to follow.', 'points': ['See notifications about class updates and decisions.', 'Request a schedule change when needed.', 'Use learning and practice tools available in your student view.']},
        ],
    },
}


def _public_context(request: Request):
    product = all_settings()
    return {
        'request': request,
        'google_ready': get_settings().ready,
        'signup_enabled': product['signup_enabled'],
        'invite_request_enabled': product['invite_request_enabled'],
        'email_verification_enabled': product['email_verification_enabled'],
        'invitation_pending': bool(request.session.get('pending_invitation')),
        'terms': terms_context(request),
    }


@router.get('/')
def home(request: Request):
    return templates.TemplateResponse('home.html', {
        **_public_context(request), 'audiences': AUDIENCES,
    }, headers={'Cache-Control': 'no-store'})


@router.get('/for-organizations')
def organizations_page(request: Request):
    return _audience_page(request, 'organizations')


@router.get('/for-teachers')
def teachers_page(request: Request):
    return _audience_page(request, 'teachers')


@router.get('/for-students')
def students_page(request: Request):
    return _audience_page(request, 'students')


def _audience_page(request: Request, key: str):
    return templates.TemplateResponse('audience.html', {
        **_public_context(request), 'audience': AUDIENCES[key],
    }, headers={'Cache-Control': 'no-store'})


@router.get('/pricing')
def pricing(request: Request):
    product = all_settings()
    return templates.TemplateResponse('pricing.html', {
        'request': request,
        'google_ready': get_settings().ready,
        'signup_enabled': product['signup_enabled'],
        'invite_request_enabled': product['invite_request_enabled'],
        'email_verification_enabled': product['email_verification_enabled'],
        'invitation_pending': bool(request.session.get('pending_invitation')),
        'terms': terms_context(request),
        'plans': PRICING_PLANS,
        'teacher_features': TEACHER_FEATURES,
        'student_benefits': STUDENT_BENEFITS,
        'faqs': FAQS,
    })


@router.get('/faq')
def faq(request: Request):
    product = all_settings()
    return templates.TemplateResponse('faq.html', {
        'request': request,
        'google_ready': get_settings().ready,
        'signup_enabled': product['signup_enabled'],
        'invite_request_enabled': product['invite_request_enabled'],
        'email_verification_enabled': product['email_verification_enabled'],
        'invitation_pending': bool(request.session.get('pending_invitation')),
        'terms': terms_context(request),
        'faqs': FAQS,
    })


@router.get('/health', include_in_schema=False)
def health():
    return {'status':'ok'}
