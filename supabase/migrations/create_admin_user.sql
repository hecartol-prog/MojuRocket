-- Create admin user and set role.
-- Run this AFTER the migration is applied.
-- Prerequisite: the user must first sign up via the app or be created in Supabase Auth.

-- Step 1: Create the user in Supabase Auth (run via Supabase Dashboard SQL editor
-- or via the management API). This uses the service role to create an auth user.

-- Step 2: Update the user's role in the public.users table.
-- The trigger handle_new_user() creates a buyer role by default.
-- We need to promote to muju_admin.

-- Find the user by email and set role
UPDATE public.users
SET role = 'muju_admin'
WHERE email = 'info@mojurocket.com';

-- Also set app_metadata role (used by frontend middleware)
-- This must be done via Supabase Auth Admin API:
-- PATCH /auth/v1/admin/users/{user_id} {"app_metadata": {"role": "muju_admin"}}

-- Verify
SELECT id, email, role, full_name FROM public.users WHERE email = 'info@mojurocket.com';