/*
const authBox = document.querySelector('.auth-box');
const authWrapper = document.querySelector('.auth-wrapper');
const switchButtonContainer = document.querySelector('.switch');
const switchButton = document.querySelector('.switch-button');
const arrowImg = document.querySelector('.right-arrow');

const loginH2 = document.querySelector('.auth-box h2:first-of-type');
const loginH3 = document.querySelector('.auth-box h3:first-of-type');
const loginForm = document.querySelector('.form1');
const registerH2 = document.querySelector('.auth-box h2:nth-of-type(2)');
const registerH3 = document.querySelector('.auth-box h3:nth-of-type(2)');
const registerForm = document.querySelector('#register-form');

let side = 'login';

// Initialize register form as hidden
registerForm.classList.add('form1');
registerForm.style.display = 'none';
registerH2.style.display = 'none';
registerH3.style.display = 'none';

function switchSide(toRegister) {
  const isRegister = toRegister;
  const pageTransformClass = isRegister ? 'borderOff_transformPageLeft' : 'borderOff_transformPageRight';
  const authBoxTransformClass = isRegister ? 'borderOff_transformAuthBoxLeft' : 'borderOff_transformAuthBoxRight';
  const switchAnimClass = isRegister ? 'switch-button-animationLeft' : 'switch-button-animationRight';

  // Update wrapper and box classes
  authWrapper.className = authWrapper.className.replace(/borderOff_transformPage\w+/, '').trim();
  authWrapper.classList.add(pageTransformClass);

  authBox.className = authBox.className.replace(/borderOff_transformAuthBox\w+/, '').trim();
  authBox.classList.add(authBoxTransformClass);

  switchButtonContainer.className = switchButtonContainer.className.replace(/switch-button-animation\w+/, '').trim();
  switchButtonContainer.classList.add(switchAnimClass);

  // Animate forms (fade out current, fade in new)
  const fadeOutClasses = ['form-opacity-in-animation'];
  const fadeInClasses = ['form-opacity-out-animation'];
  const showRegister = isRegister;

  // Toggle opacity classes for login form
  [loginH2, loginH3, loginForm].forEach(el => {
    el.classList.remove(...fadeOutClasses);
    el.classList.add(...fadeInClasses);
  });

  // Toggle opacity classes for register form
  [registerH2, registerH3, registerForm].forEach(el => {
    el.classList.remove(...fadeInClasses);
    el.classList.add(...fadeOutClasses);
  });

  setTimeout(() => {
    if (showRegister) {
      // Show register, hide login
      loginH2.style.display = 'none';
      loginH3.style.display = 'none';
      loginForm.style.display = 'none';

      registerH2.style.display = 'block';
      registerH3.style.display = 'block';
      registerForm.style.display = 'flex';
    } else {
      // Show login, hide register
      loginH2.style.display = 'block';
      loginH3.style.display = 'block';
      loginForm.style.display = 'flex';

      registerH2.style.display = 'none';
      registerH3.style.display = 'none';
      registerForm.style.display = 'none';
    }

    // Clean up classes
    [loginH2, loginH3, loginForm, registerH2, registerH3, registerForm].forEach(el => {
      el.classList.remove('form-opacity-in-animation', 'form-opacity-out-animation');
    });
  }, 201);
}

switchButton.addEventListener('click', () => {
  switchButton.classList.add('switchBegin');
  switchButton.disabled = true;

  if (side === 'login') {
    switchSide(true);
    side = 'register';
    setTimeout(() => {
      arrowImg.src = '/static/img/4-arrows-right-flipped.png';
    }, 220);
  } else {
    switchSide(false);
    side = 'login';
    setTimeout(() => {
      arrowImg.src = '/static/img/4-arrows-right.png';
    }, 220);
  }

  setTimeout(() => {
    switchButton.classList.remove('switchBegin');
    switchButton.disabled = false;
  }, 601);
});
*/


//switch between register and login
const authBox = document.querySelector('.auth-box')
const authWrapper = document.querySelector('.auth-wrapper')
const switchButtonContainer = document.querySelector('.switch')
const switchButton = document.querySelector('.switch-button')
const arrowImg = document.querySelector('.right-arrow')
const loginForm = document.querySelector('.form1')
const loginH2 = document.querySelector('.auth-box h2:first-of-type')
const loginH3 = document.querySelector('.auth-box h3:first-of-type')
const registerForm = document.querySelector('#register-form')
const registerH2 = document.querySelector('.auth-box h2:nth-of-type(2)')
const registerH3 = document.querySelector('.auth-box h3:nth-of-type(2)')
let side = 'login'

registerForm.classList.add('form1')
registerForm.setAttribute('style', 'display: none;')
registerH2.setAttribute('style', 'display: none;')
registerH3.setAttribute('style', 'display: none;')

function loginSide() {
    //removing then adding classes

    authWrapper.classList.remove('borderOff_transformPageLeft')
    authBox.classList.remove('borderOff_transformAuthBoxLeft')
    switchButtonContainer.classList.remove('switch-button-animationLeft')

    authWrapper.classList.add('borderOff_transformPageRight')
    authBox.classList.add('borderOff_transformAuthBoxRight')
    switchButtonContainer.classList.add('switch-button-animationRight')

    //adding animation to form through classes.  timing animations with delays from settimeout

    loginH2.classList.remove('form-opacity-in-animation')
    loginH3.classList.remove('form-opacity-in-animation')
    loginForm.classList.remove('form-opacity-in-animation')

    loginH2.classList.add('form-opacity-out-animation')
    loginH3.classList.add('form-opacity-out-animation')
    loginForm.classList.add('form-opacity-out-animation')

    registerH2.classList.remove('form-opacity-out-animation')
    registerH3.classList.remove('form-opacity-out-animation')
    registerForm.classList.remove('form-opacity-out-animation')

    registerH2.classList.add('form-opacity-in-animation')
    registerH3.classList.add('form-opacity-in-animation')
    registerForm.classList.add('form-opacity-in-animation')

    setTimeout(() => {
        loginH2.setAttribute('style', 'display: none;')
        loginH3.setAttribute('style', 'display: none;')
        loginForm.setAttribute('style', 'display: none;')

        loginH2.classList.remove('form-opacity-out-animation')
        loginH3.classList.remove('form-opacity-out-animation')
        loginForm.classList.remove('form-opacity-out-animation')

        registerForm.setAttribute('style', 'display: flex;')
        registerH2.setAttribute('style', 'display: block;')
        registerH3.setAttribute('style', 'display: block;')

        registerH2.classList.add('form-opacity-in-animation')
        registerH3.classList.add('form-opacity-in-animation')
        registerForm.classList.add('form-opacity-in-animation')

        //loginForm.setAttribute('style', 'display: block;')
    },201)
}

function registerSide() {
    //same dealio
    
    authWrapper.classList.remove('borderOff_transformPageRight')
    authBox.classList.remove('borderOff_transformAuthBoxRight')
    switchButtonContainer.classList.remove('switch-button-animationRight')

    authWrapper.classList.add('borderOff_transformPageLeft')
    authBox.classList.add('borderOff_transformAuthBoxLeft')
    switchButtonContainer.classList.add('switch-button-animationLeft')

    //adding animation to form through classes.  timing animations with delays from settimeout

    loginH2.classList.remove('form-opacity-out-animation')
    loginH3.classList.remove('form-opacity-out-animation')
    loginForm.classList.remove('form-opacity-out-animation')

    loginH2.classList.add('form-opacity-in-animation')
    loginH3.classList.add('form-opacity-in-animation')
    loginForm.classList.add('form-opacity-in-animation')

    registerH2.classList.remove('form-opacity-in-animation')
    registerH3.classList.remove('form-opacity-in-animation')
    registerForm.classList.remove('form-opacity-in-animation')

    registerH2.classList.add('form-opacity-out-animation')
    registerH3.classList.add('form-opacity-out-animation')
    registerForm.classList.add('form-opacity-out-animation')

    setTimeout(() => {
        loginH2.setAttribute('style', 'display: block;')
        loginH3.setAttribute('style', 'display: block;')
        loginForm.setAttribute('style', 'display: flex;')

        loginH2.classList.remove('form-opacity-in-animation')
        loginH3.classList.remove('form-opacity-in-animation')
        loginForm.classList.remove('form-opacity-in-animation')

        registerForm.setAttribute('style', 'display: none;')
        registerH2.setAttribute('style', 'display: none;')
        registerH3.setAttribute('style', 'display: none;')

        registerH2.classList.remove('form-opacity-out-animation')
        registerH3.classList.remove('form-opacity-out-animation')
        registerForm.classList.remove('form-opacity-out-animation')

    },201)

    setTimeout(() => {
        
    },401)
    
    console.log(side)
}

//event listener

switchButton.addEventListener('click', () => {
    switchButton.classList.add('switchBegin')
    switchButton.disabled = true
    if (side === 'login') {
        loginSide()

        //switching variable
        side = 'register'
        setTimeout(() => {
            arrowImg.src = '/static/img/4-arrows-right-flipped.png'
        },220)
    } else {
        registerSide()

        //reseting variable
        side = 'login'
        setTimeout(() => {
            arrowImg.src = '/static/img/4-arrows-right.png'
        },220)
    }
    setTimeout(() => {
        switchButton.classList.remove('switchBegin')
        switchButton.disabled = false
    },601)
})
