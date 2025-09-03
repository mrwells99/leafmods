const accountProfileMenuButton = document.querySelector('.account-profile')
const accountDonationsMenuButton = document.querySelector('.account-donations')
const accountAPIKeysMenuButton = document.querySelector('.account-API-keys')
const accountSecurityMenuButton = document.querySelector('.account-security')

const profileDisplayNone = document.querySelector('.account-profile-box')
const donationsDisplayNone = document.querySelector('.account-donations-box-display')

let currentMenuChoice = 'profile'

// On load all displays are none except Profile

//Profile display none toggle

function setProfileDisplayNone() {
    profileDisplayNone.classList.remove('account-profile-box')
    profileDisplayNone.classList.add('account-profile-box-display')
    console.log('profile display none')
}

//Donations display none toggle

function setDonationsDisplayNone() {
    donationsDisplayNone.classList.remove('account-donations-box')
    donationsDisplayNone.classList.add('account-donations-box-display')
    console.log('donations display none')
}

//adding event to menu on load

function giveMenuEvents() {
    accountProfileMenuButton.addEventListener('click', () => {
        setDonationsDisplayNone()
        profileDisplayNone.classList.remove('account-profile-box-display')
        profileDisplayNone.classList.add('account-profile-box')
        
        
    })
    accountDonationsMenuButton.addEventListener('click', () => {
        setProfileDisplayNone()
        donationsDisplayNone.classList.remove('account-donations-box-display')
        donationsDisplayNone.classList.add('account-donations-box')
        
    })
    accountAPIKeysMenuButton.addEventListener('click', () => {
        setProfileDisplayNone()
        setDonationsDisplayNone()
       
    })
    accountSecurityMenuButton.addEventListener('click', () => {
        setProfileDisplayNone()
        setDonationsDisplayNone()
        
    })
}
giveMenuEvents()
