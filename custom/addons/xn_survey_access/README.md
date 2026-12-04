# xn_survey_access

Employees see and fill only the surveys assigned to them. Survey settings,
participant lists and completion statistics stay with survey owners and
administrators.

## Roles (Settings > Users > Surveys)

| Role | Who | Can |
|---|---|---|
| Respondent | every internal user (implied by Internal User) | Surveys to Fill app: own invitations only, fill in / review own answers |
| User | survey owners | stock: create surveys, read all surveys and responses |
| Administrator | survey admins | stock: everything |

"Assigned" means the person was invited through the survey's **Share** button
(an invitation creates a `survey.user_input` for their contact). To assign a
form to everyone, invite the employees from Share.

## What a Respondent gets

- **Surveys to Fill** app: kanban/list of `survey.user_input` rows on their own
  partner (record rule + action domain), with Start / Continue / Review.
- Read on `survey.user_input` (own rows only, no test entries). No access to
  `survey.survey`, `survey.question`, answer lines or the Surveys app, so no
  settings, participants, counts or results pages (`/survey/results/` needs
  survey read access).
- Survey title/description come from related fields (computed as superuser).

## Frontend restriction

`controllers/main.py` overrides `_check_validity`: an internal user without
Surveys / User can only open an answer that is theirs and is not a test
entry. This blocks starting a "public" survey from its link without an
invitation, `/survey/test/`, and printing someone else's answers or a blank
questionnaire. The bare survey link redirects to the user's own invitation if
one exists. Portal and public visitors keep stock behaviour.

Live sessions (`/s/<code>`) therefore only admit invited employees.

## Anonymous surveys

Options > Participants > **Anonymous Answers** (and **Hide Sender**, ticked with
it: invitations come from the company address, not the person who shares).
Locked once anyone has been invited or has answered; duplicate the survey to
change it. Not available for certifications, live sessions or limited attempts.

Stock "Anyone with the link" is not anonymous: a logged-in employee's name and
email are saved with the answer.

How it works: two `survey.user_input` records with no stored link.

| | Invitation (`xn_is_invitation`) | Answer |
|---|---|---|
| Name / email | yes | never |
| Answer lines | never | yes |
| Created / updated by | OdooBot | OdooBot (also on the lines) |
| Times | when invited; not when answered | day only (midnight UTC) |
| Seen by HR under | Registered | Participations, Results |

* The answer's token is an HMAC of the invitation's token with the database
  secret, so a person can leave and resume. On submission the invitation turns
  Completed and the answer gets a random token; after that nobody can
  recompute the link, and the respondent cannot reopen the answers.
* An invited person with an Odoo login must be logged in as themselves.
* "Anyone with the link" + anonymous: no invitation needed, employees included,
  but people can answer more than once. Use "Invited people only" otherwise.
* "X just participated" notifications are not sent for anonymous surveys.

Limits: with very few respondents, HR can guess from who has completed and
when they looked. Whatever people type (a name, an email question) is kept.
Someone with server access could match web server logs to the database while
a survey is being filled in.

Anything new that writes to answers must go through `_xn_as_nobody()` and
`_xn_blur_times()`.

## Invitation message

Share opens with the "Survey invitation" template (`mail_template_survey_invite`,
noupdate, so HR's rewording survives upgrades). **Template** at the top of the
window picks another one or creates one; it replaces the message. If the survey
button is removed from the text it is added back at the end on sending.

## Tests

`tests/test_survey_access.py`, over HTTP. On a database copy:
`odoo-bin -d <copy> -u xn_survey_access --test-enable --test-tags /xn_survey_access --stop-after-init`

## Install hook (one-time, not reverted on uninstall)

1. Removes Surveys User/Administrator from the default new-user template
   (stock `survey` puts Administrator there, so every new user got full rights).
2. Makes hr@auditree.com Surveys / Administrator and Responsible for the surveys
   of the people in `HAND_OVER_TO_HR` (Shaik Danyal, who asked to have survey
   rights on the HR login only); they lose their rights although they created
   surveys.
3. Removes Surveys User/Administrator from every user except: settings
   administrators, survey owners (Responsible or creator of any survey), and
   members of groups that still imply Surveys / User. The logins are logged
   (`xn_survey_access: removing Surveys rights from ...`). To give someone
   survey management back, set Surveys = User on their user.

Security data also cuts `hr_recruitment_survey`'s link Interviewer -> Surveys /
User. xn_recruitment puts every panel member in Interviewer, and Recruitment
Officer/Manager imply Interviewer, so that link gave most staff full survey
rights. Interview surveys on jobs are unused here; recruiters who start using
them need Surveys = User. Uninstalling restores neither change.
