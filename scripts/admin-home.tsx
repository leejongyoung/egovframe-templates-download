import Loader from '@components/Loader'
import useUser from '@hooks/useUser'
import { useRouter } from 'next/router'
import React, { useEffect } from 'react'

// The sample employee menu includes board management, but not statistics.
const Home = () => {
  const { user } = useUser()
  const router = useRouter()

  useEffect(() => {
    if (user) {
      const destination = user.roleId === 'ROLE_EMPLOYEE' ? '/board' : '/statistics'
      void router.replace(destination)
    }
  }, [user, router])

  return <Loader />
}

export default Home
