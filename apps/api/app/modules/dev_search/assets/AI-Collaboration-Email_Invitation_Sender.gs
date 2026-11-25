/**
 * Independent outreach sender. Add to the SAME spreadsheet-bound Apps Script
 * project as GitHub_User_Collector.gs.
 * Requires Advanced Drive service (Drive API v3).
 * All rows in GitHub Users with a valid email are eligible, whether the email is public on their profile or came
 * from a commit (email_source tells them apart).
 * Commit Email Review rows are never used for outreach.
 * doPost also takes GitHub developers exported from the ERP (target: "github") into GitHub Users.
 */
const OUTREACH = {
  TEMPLATE_SHEET_ID: '1aCbZvgpq_Caqepc4oHmSiW1jFv4bdAHw7qjjdGHkfEc',
  BATCH_SIZE: 10,
  MAX_PER_RUN: 5,
  DELAY_MS: 5000,
  SUBJECT: 'Invitation to Join AI Collaboration',
  SENDER_NAME: 'AI Collaboration',
  SERVER_SHEET: 'Server Users',
  SERVER_HEADERS: ['user_id', 'name', 'email', 'email_status', 'invite_status',
    'invite_time', 'doc_share', 'imported_at'],
  // GitHub developers exported from the ERP (GitHub → Developers → Export to sheet) go here, profile and commit
  // emails alike; email_source tells them apart. Missing columns are added at the end of row 1.
  GITHUB_SHEET: 'GitHub Users',
  GITHUB_HEADERS: ['username', 'name', 'email', 'country', 'keyword', 'location', 'company', 'profile',
    'repos', 'followers', 'email_status', 'invite_status', 'invite_time', 'doc_share', 'outreach_approved',
    'email_source', 'commit_url', 'hireable', 'blog', 'exported_by', 'imported_at', 'repository'],
  MAX_IMPORT_PER_REQUEST: 500
};

// Statuses that mean "never contact this row again".
const OUTREACH_STOP_STATUSES = ['OPTED_OUT', 'UNSUBSCRIBED', 'DO_NOT_CONTACT'];

// Sharing errors that won't go away by trying again (e.g. their company's Google Workspace refuses files from
// outside it): the row gets invite_status SHARE_BLOCKED, the reason in doc_share, and is never shared again.
const SHARE_PERMANENT_ERRORS = [
  'disabled the ability to receive items from outside',
  'cannot share',
  'not allowed to share',
  'invalid email',
  'invalid sharing request',
  'no account'
];

/** A short reason for a permanent sharing error, or '' when it may work later. */
function permanentShareError_(err) {
  const text = String(err && err.message || err);
  const lower = text.toLowerCase();
  if (!SHARE_PERMANENT_ERRORS.some(p => lower.indexOf(p) >= 0)) return '';
  if (lower.indexOf('outside') >= 0) return 'Blocked: their organization refuses files from outside it';
  const m = text.match(/User message: "([^"]+)"/);
  return 'Blocked: ' + (m ? m[1] : text).slice(0, 200);
}

function invitationMessage_(name, link) {
  return `Hi ${name || 'there'},\n\nI came across your public GitHub profile and wanted to share a potential software collaboration opportunity.\n\n${link ? 'More information: ' + link + '\n\n' : ''}If you are interested, feel free to reply. If you prefer not to receive further messages, just let me know.\n\nBest regards`;
}

/** Message for users of our own platform (Server Users sheet). */
function serverUserMessage_(name, link) {
  return `Hi ${name || 'there'},\n\nAs a member of our platform, we'd like to invite you to an AI collaboration opportunity.\n\n${link ? 'More information: ' + link + '\n\n' : ''}If you are interested, feel free to reply. If you prefer not to receive further messages, just let me know.\n\nBest regards`;
}

// =====================================================
// IMPORT USERS FROM OUR SERVER
// =====================================================

function serverUsersSheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName(OUTREACH.SERVER_SHEET);
  if (!sheet) sheet = ss.insertSheet(OUTREACH.SERVER_SHEET);
  if (sheet.getLastRow() === 0) {
    sheet.appendRow(OUTREACH.SERVER_HEADERS);
    sheet.setFrozenRows(1);
  }
  return sheet;
}

/**
 * Appends users to the Server Users sheet, skipping invalid and duplicate emails.
 * users: [{ id, name, email }]
 * Returns { added, skipped }.
 */
function importServerUsers(users) {
  if (!Array.isArray(users)) throw new Error('users must be an array');
  if (users.length > OUTREACH.MAX_IMPORT_PER_REQUEST) {
    throw new Error('Too many users in one request (max ' + OUTREACH.MAX_IMPORT_PER_REQUEST + ')');
  }
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(30000)) throw new Error('Sheet is busy, retry later');
  try {
    const sheet = serverUsersSheet_();
    const c = outreachColumns_(sheet);
    const existing = new Set();
    if (sheet.getLastRow() > 1) {
      sheet.getRange(2, c.email, sheet.getLastRow() - 1, 1).getValues()
        .forEach(r => existing.add(String(r[0]).trim().toLowerCase()));
    }
    const width = sheet.getLastColumn();
    const headers = sheet.getRange(1, 1, 1, width).getValues()[0];
    const rows = [];
    let skipped = 0;
    users.forEach(u => {
      const email = String((u && u.email) || '').trim().toLowerCase();
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) || existing.has(email)) {
        skipped++;
        return;
      }
      existing.add(email);
      const values = {
        user_id: u.id != null ? String(u.id) : '',
        name: String(u.name || '').trim(),
        email: email,
        email_status: 'NOT_SENT',
        invite_status: 'NOT_SHARED',
        invite_time: '',
        doc_share: '',
        imported_at: new Date()
      };
      rows.push(headers.map(h => (h in values ? values[h] : '')));
    });
    if (rows.length) {
      sheet.getRange(sheet.getLastRow() + 1, 1, rows.length, width).setValues(rows);
    }
    return { added: rows.length, skipped: skipped };
  } finally {
    lock.releaseLock();
  }
}

// =====================================================
// IMPORT GITHUB DEVELOPERS FROM THE ERP
// =====================================================

function githubUsersSheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName(OUTREACH.GITHUB_SHEET);
  if (!sheet) sheet = ss.insertSheet(OUTREACH.GITHUB_SHEET);
  if (sheet.getLastRow() === 0) {
    sheet.appendRow(OUTREACH.GITHUB_HEADERS);
    sheet.setFrozenRows(1);
    return sheet;
  }
  // An existing tab: add any missing column at the end, keeping the ones it has where they are.
  const headers = sheet.getRange(1, 1, 1, sheet.getLastColumn()).getValues()[0].map(h => String(h).trim());
  const missing = OUTREACH.GITHUB_HEADERS.filter(h => headers.indexOf(h) < 0);
  if (missing.length) sheet.getRange(1, headers.length + 1, 1, missing.length).setValues([missing]);
  return sheet;
}

/**
 * Appends GitHub developers to the GitHub Users tab, skipping invalid emails and those already in it (by email or
 * by username). users: [{ username, name, email, email_source, commit_url, country, keyword, location, company,
 * profile, repository, repos, followers, hireable, blog, exported_by }]; any key matching a column heading is written there.
 * Returns { added, skipped }.
 */
function importGithubUsers(users) {
  if (!Array.isArray(users)) throw new Error('users must be an array');
  if (users.length > OUTREACH.MAX_IMPORT_PER_REQUEST) {
    throw new Error('Too many users in one request (max ' + OUTREACH.MAX_IMPORT_PER_REQUEST + ')');
  }
  if (!users.length) return { added: 0, skipped: 0 };
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(30000)) throw new Error('Sheet is busy, retry later');
  try {
    const sheet = githubUsersSheet_();
    const width = sheet.getLastColumn();
    const headers = sheet.getRange(1, 1, 1, width).getValues()[0].map(h => String(h).trim());
    const emailCol = headers.indexOf('email'), userCol = headers.indexOf('username');
    const emails = new Set(), usernames = new Set();
    if (sheet.getLastRow() > 1) {
      sheet.getRange(2, 1, sheet.getLastRow() - 1, width).getValues().forEach(r => {
        if (emailCol >= 0) emails.add(String(r[emailCol]).trim().toLowerCase());
        if (userCol >= 0) usernames.add(String(r[userCol]).trim().toLowerCase());
      });
    }
    const rows = [];
    let skipped = 0;
    users.forEach(u => {
      const email = String((u && u.email) || '').trim().toLowerCase();
      const username = String((u && u.username) || '').trim().toLowerCase();
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) || emails.has(email) || (username && usernames.has(username))) {
        skipped++;
        return;
      }
      emails.add(email);
      if (username) usernames.add(username);
      const values = Object.assign({}, u, {
        email: email,
        email_source: u.email_source === 'commit' ? 'commit' : 'profile',
        email_status: 'NOT_SENT',
        invite_status: 'NOT_SHARED',
        invite_time: '',
        doc_share: '',
        imported_at: new Date()
      });
      rows.push(headers.map(h => (h in values && values[h] != null ? values[h] : '')));
    });
    if (rows.length) {
      sheet.getRange(sheet.getLastRow() + 1, 1, rows.length, width).setValues(rows);
    }
    return { added: rows.length, skipped: skipped };
  } finally {
    lock.releaseLock();
  }
}

/**
 * Web-app endpoint. Deploy > New deployment > Web app
 * (Execute as: Me, Who has access: Anyone). After changing this script, Deploy > Manage deployments > Edit >
 * New version, so the same URL runs the new code.
 * Optional: set IMPORT_SECRET in Script Properties to require a "secret" field.
 *
 * POST body (JSON):
 *   GitHub developers from the ERP:   { "target": "github", "users": [{ "username": "...", "email": "...", ... }] }
 *   Users of our own platform:        { "users": [{ "id": 1, "name": "Jane", "email": "jane@example.com" }] }
 * Answers { ok, target, added, skipped } (target: "github" or "server"), or { ok: false, error }.
 * An empty users list only checks the connection (and the secret).
 */
function doPost(e) {
  const reply = obj => ContentService.createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
  try {
    const expected = PropertiesService.getScriptProperties().getProperty('IMPORT_SECRET');
    const body = JSON.parse((e && e.postData && e.postData.contents) || '{}');
    // Secret is optional: only enforced when IMPORT_SECRET is set in Script Properties.
    if (expected && body.secret !== expected) return reply({ ok: false, error: 'unauthorized' });
    if (body.target === 'github') {
      return reply(Object.assign({ ok: true, target: 'github' }, importGithubUsers(body.users || [])));
    }
    return reply(Object.assign({ ok: true, target: 'server' }, importServerUsers(body.users)));
  } catch (err) {
    return reply({ ok: false, error: String(err) });
  }
}

function outreachColumns_(sheet) {
  const headers = sheet.getRange(1, 1, 1, sheet.getLastColumn()).getValues()[0];
  const required = ['name', 'email', 'email_status', 'invite_status', 'invite_time', 'doc_share'];
  const cols = {};
  required.forEach(key => {
    const i = headers.indexOf(key);
    if (i < 0) throw new Error('Missing column: ' + key + '. Add it to GitHub Users row 1.');
    cols[key] = i + 1;
  });
  return cols;
}

function outreachState_() {
  const props = PropertiesService.getScriptProperties();
  return {
    id: props.getProperty('OUTREACH_BATCH_ID') || '',
    url: props.getProperty('OUTREACH_BATCH_URL') || '',
    count: Number(props.getProperty('OUTREACH_BATCH_COUNT') || 0)
  };
}
function saveOutreachState_(state) {
  PropertiesService.getScriptProperties().setProperties({
    OUTREACH_BATCH_ID: state.id,
    OUTREACH_BATCH_URL: state.url,
    OUTREACH_BATCH_COUNT: String(state.count)
  });
}
function outreachBatch_() {
  let state = outreachState_();
  if (!state.id || state.count >= OUTREACH.BATCH_SIZE) {
    const template = DriveApp.getFileById(OUTREACH.TEMPLATE_SHEET_ID);
    const copy = template.makeCopy(template.getName() + ' - invitations ' + new Date().toISOString());
    state = { id: copy.getId(), url: copy.getUrl(), count: 0 };
    saveOutreachState_(state);
  }
  return state;
}

/** Run manually, or schedule with createSenderTrigger(). */
function sendApprovedInvitations() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(10000)) return;
  try {
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const sources = [
      { sheet: ss.getSheetByName(OUTREACH.SERVER_SHEET), message: serverUserMessage_ },
      { sheet: ss.getSheetByName('GitHub Users'), message: invitationMessage_ }
    ];
    let count = 0;
    for (const src of sources) {
      if (count >= OUTREACH.MAX_PER_RUN) break;
      count += processOutreachSheet_(src.sheet, src.message, OUTREACH.MAX_PER_RUN - count);
    }
    Logger.log('Processed ' + count + ' contacts.');
  } finally { lock.releaseLock(); }
}

/** Sends email + doc share for up to `limit` rows of one sheet. Returns rows processed. */
function processOutreachSheet_(sheet, messageFn, limit) {
    if (!sheet || sheet.getLastRow() < 2) return 0;
    const c = outreachColumns_(sheet);
    const data = sheet.getRange(2, 1, sheet.getLastRow() - 1, sheet.getLastColumn()).getValues();
    let count = 0;
    for (let i = 0; i < data.length && count < limit; i++) {
      const row = data[i], rowNumber = i + 2;
      const email = String(row[c.email - 1] || '').trim();
      const emailStatus = String(row[c.email_status - 1] || '').trim().toUpperCase();
      const inviteStatus = String(row[c.invite_status - 1] || '').trim().toUpperCase();
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) continue;
      if (OUTREACH_STOP_STATUSES.includes(emailStatus) ||
          OUTREACH_STOP_STATUSES.includes(inviteStatus)) continue;
      if (emailStatus === 'EMAIL_SENT' && (inviteStatus === 'SHARED' || inviteStatus === 'SHARE_BLOCKED')) continue;
      if (emailStatus === 'SENDING' || inviteStatus === 'SHARING') continue;
      const name = String(row[c.name - 1] || '').trim();
      // Only rows where something was done this run (an email sent, a doc shared) use up the run's limit, so rows
      // that keep failing can't crowd out new ones.
      let progressed = false;
      // Track each action separately so failures can be retried without resending email.
      if (emailStatus !== 'EMAIL_SENT') {
        sheet.getRange(rowNumber, c.email_status).setValue('SENDING');
        SpreadsheetApp.flush();
        try {
          MailApp.sendEmail({to: email, subject: OUTREACH.SUBJECT,
            body: messageFn(name, ''), name: OUTREACH.SENDER_NAME});
          sheet.getRange(rowNumber, c.email_status).setValue('EMAIL_SENT');
          sheet.getRange(rowNumber, c.invite_time).setValue(new Date());
          progressed = true;
        } catch (e) {
          sheet.getRange(rowNumber, c.email_status).setValue('EMAIL_FAILED');
          Logger.log('Email failed for row ' + rowNumber + ': ' + e);
          continue;
        }
        Utilities.sleep(OUTREACH.DELAY_MS);
      }
      if (inviteStatus !== 'SHARED' && inviteStatus !== 'SHARE_BLOCKED') {
        try {
          const batch = outreachBatch_();
          sheet.getRange(rowNumber, c.invite_status).setValue('SHARING');
          SpreadsheetApp.flush();
          Drive.Permissions.create({type:'user', role:'reader', emailAddress:email}, batch.id, {
            sendNotificationEmail:true,
            emailMessage:messageFn(name, batch.url)
          });
          sheet.getRange(rowNumber, c.invite_status).setValue('SHARED');
          sheet.getRange(rowNumber, c.doc_share).setValue(batch.url);
          batch.count++;
          saveOutreachState_(batch);
          progressed = true;
        } catch (e) {
          const blocked = permanentShareError_(e);
          if (blocked) {
            // Never possible for this address: stop trying, and say why in the sheet.
            sheet.getRange(rowNumber, c.invite_status).setValue('SHARE_BLOCKED');
            sheet.getRange(rowNumber, c.doc_share).setValue(blocked);
            Logger.log('Sharing blocked for row ' + rowNumber + ': ' + blocked);
          } else {
            sheet.getRange(rowNumber, c.invite_status).setValue('SHARE_FAILED');  // tried again next run
            Logger.log('Sharing failed for row ' + rowNumber + ': ' + e);
          }
        }
      }
      if (progressed) count++;
    }
    return count;
}

function createSenderTrigger() {
  deleteSenderTriggers();
  ScriptApp.newTrigger('sendApprovedInvitations').timeBased().everyHours(6).create();
}
function deleteSenderTriggers() {
  ScriptApp.getProjectTriggers().forEach(t => {
    if (t.getHandlerFunction() === 'sendApprovedInvitations') ScriptApp.deleteTrigger(t);
  });
}
