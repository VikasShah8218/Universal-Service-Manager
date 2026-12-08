export interface CentralUser {
  username: string
  isAdmin: boolean
}

export interface Session {
  /** live: one local agent (API token) · central: Central Manager login · demo: sample data */
  mode: 'live' | 'demo' | 'central'
  token: string
  user?: CentralUser
}
