document.addEventListener('DOMContentLoaded', function () {
  // Logout confirmation
  var logoutForm = document.querySelector('form[data-logout-form]');
  if (logoutForm) {
    logoutForm.addEventListener('submit', function (event) {
      var ok = window.confirm('Are you sure you want to log out?');
      if (!ok) {
        event.preventDefault();
      }
    });
  }
});

