// Keep loading errors visible even if WebGL or the module cannot initialize.
import('./src.js').catch(error => {
  const alert = document.getElementById('app-error');
  alert.hidden = false;
  alert.textContent = 'Не удалось открыть 3D-сцену. Проверьте поддержку WebGL и запуск через python serve.py. ' + error.message;
  document.getElementById('stats').textContent = '3D-сцена недоступна';
});
