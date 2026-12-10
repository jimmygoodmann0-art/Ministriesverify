// Google Apps Script mailer for the verification system alerts.
// 1. Go to script.google.com > New project, paste this file.
// 2. Project Settings > Script properties > add  TOKEN = a long random text (20+ characters).
// 3. Deploy > New deployment > type "Web app": Execute as "Me", Who has access "Anyone". Copy the web app URL.
// 4. On Render set APPS_SCRIPT_URL = that URL, APPS_SCRIPT_TOKEN = the same TOKEN, ALERT_EMAIL = who receives alerts.
// Without the token nobody can send mail through the URL.
function doPost(e) {
  try {
    var data = JSON.parse(e.postData.contents);
    var token = PropertiesService.getScriptProperties().getProperty('TOKEN');
    if (!token || data.token !== token) return ContentService.createTextOutput('denied');
    MailApp.sendEmail(String(data.to), String(data.subject).slice(0, 200), String(data.body).slice(0, 20000));
    return ContentService.createTextOutput('ok');
  } catch (err) {
    return ContentService.createTextOutput('error ' + err);
  }
}
