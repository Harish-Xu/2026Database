-- 015：群组共享 + 课程级知识点 + 两类对话收口
--
-- 本迁移做四件事：
-- 1. 新增群组（study_groups / group_members）与三类共享（课程 / 会话 / 知识点）；
-- 2. 把知识点从 tags 里独立出来（knowledge_points + conversation_knowledge_points）；
-- 3. 掌握度与答题记录改用 knowledge_point_id；
-- 4. 批注支持群组讨论（group_id + parent_id），组内讨论只对同组可见。
--
-- 说明：知识点按课程归属，课程成员天然共享；群组共享课程时，会话与知识点按
-- group_courses 派生可见，不需要物化共享行。

-- 全新初始化时 views.sql 尚未执行，这里确保 t2s schema 存在（末尾会重建掌握度视图）
CREATE SCHEMA IF NOT EXISTS t2s;

-- ---------------------------------------------------------------------------
-- 1. 群组
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS app.study_groups (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        varchar(60) NOT NULL,
    description text,
    owner_id    bigint      NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
    join_code   varchar(12),
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT study_groups_name_nonempty CHECK (length(btrim(name)) > 0),
    CONSTRAINT study_groups_join_code_unique UNIQUE (join_code)
);

CREATE TABLE IF NOT EXISTS app.group_members (
    group_id  bigint      NOT NULL REFERENCES app.study_groups(id) ON DELETE CASCADE,
    user_id   bigint      NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
    role      varchar(10) NOT NULL DEFAULT 'member',
    joined_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (group_id, user_id),
    CONSTRAINT group_members_role_check CHECK (role IN ('leader', 'member'))
);

CREATE UNIQUE INDEX IF NOT EXISTS group_members_one_leader
    ON app.group_members (group_id) WHERE role = 'leader';
CREATE INDEX IF NOT EXISTS group_members_user_idx ON app.group_members (user_id);

-- 建群时自动把 owner 记为组长
CREATE OR REPLACE FUNCTION app.create_group_leader() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO app.group_members (group_id, user_id, role)
    VALUES (NEW.id, NEW.owner_id, 'leader')
    ON CONFLICT (group_id, user_id) DO UPDATE SET role = 'leader';
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_study_groups_leader ON app.study_groups;
CREATE TRIGGER trg_study_groups_leader
    AFTER INSERT ON app.study_groups
    FOR EACH ROW EXECUTE FUNCTION app.create_group_leader();

-- 组长不能被直接移除，必须先转移组长身份
CREATE OR REPLACE FUNCTION app.protect_group_leader() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.role = 'leader' THEN
        RAISE EXCEPTION 'group % must keep a leader', OLD.group_id
            USING ERRCODE = '23514';
    END IF;
    RETURN OLD;
END;
$$;

DROP TRIGGER IF EXISTS trg_group_members_leader ON app.group_members;
CREATE TRIGGER trg_group_members_leader
    BEFORE DELETE ON app.group_members
    FOR EACH ROW EXECUTE FUNCTION app.protect_group_leader();

-- ---------------------------------------------------------------------------
-- 2. 知识点：课程级实体（先建，供群组共享引用）
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS app.knowledge_points (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    course_id   bigint      NOT NULL REFERENCES app.courses(id) ON DELETE CASCADE,
    name        varchar(80) NOT NULL,
    description text,
    origin      varchar(10) NOT NULL DEFAULT 'manual',
    created_by  bigint      REFERENCES app.users(id) ON DELETE SET NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT knowledge_points_name_nonempty CHECK (length(btrim(name)) > 0),
    CONSTRAINT knowledge_points_origin_check CHECK (origin IN ('manual', 'llm'))
);
CREATE UNIQUE INDEX IF NOT EXISTS knowledge_points_course_name_lower
    ON app.knowledge_points (course_id, lower(btrim(name)));
CREATE INDEX IF NOT EXISTS knowledge_points_course_idx
    ON app.knowledge_points (course_id);

-- ---------------------------------------------------------------------------
-- 3. 群组共享：课程 / 会话 / 知识点
--    permission = 'comment' 表示只读 + 可写自己的批注（组内讨论）
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS app.group_courses (
    group_id   bigint      NOT NULL REFERENCES app.study_groups(id) ON DELETE CASCADE,
    course_id  bigint      NOT NULL REFERENCES app.courses(id) ON DELETE CASCADE,
    permission varchar(10) NOT NULL DEFAULT 'comment',
    shared_by  bigint      NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
    shared_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (group_id, course_id),
    CONSTRAINT group_courses_permission_check CHECK (permission IN ('read', 'comment'))
);
CREATE INDEX IF NOT EXISTS group_courses_course_idx ON app.group_courses (course_id);

CREATE TABLE IF NOT EXISTS app.group_conversations (
    group_id        bigint      NOT NULL REFERENCES app.study_groups(id) ON DELETE CASCADE,
    conversation_id bigint      NOT NULL REFERENCES app.conversations(id) ON DELETE CASCADE,
    permission      varchar(10) NOT NULL DEFAULT 'comment',
    shared_by       bigint      NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
    shared_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (group_id, conversation_id),
    CONSTRAINT group_conversations_permission_check CHECK (permission IN ('read', 'comment'))
);
CREATE INDEX IF NOT EXISTS group_conversations_conv_idx
    ON app.group_conversations (conversation_id);

CREATE TABLE IF NOT EXISTS app.group_knowledge_points (
    group_id           bigint      NOT NULL REFERENCES app.study_groups(id) ON DELETE CASCADE,
    knowledge_point_id bigint      NOT NULL REFERENCES app.knowledge_points(id) ON DELETE CASCADE,
    permission         varchar(10) NOT NULL DEFAULT 'comment',
    shared_by          bigint      NOT NULL REFERENCES app.users(id) ON DELETE CASCADE,
    shared_at          timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (group_id, knowledge_point_id),
    CONSTRAINT group_knowledge_points_permission_check
        CHECK (permission IN ('read', 'comment'))
);
CREATE INDEX IF NOT EXISTS group_knowledge_points_kp_idx
    ON app.group_knowledge_points (knowledge_point_id);

-- 共享者必须是群成员；课程分享还要求共享者能访问该课程
CREATE OR REPLACE FUNCTION app.check_group_share() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM app.group_members
         WHERE group_id = NEW.group_id AND user_id = NEW.shared_by
    ) THEN
        RAISE EXCEPTION 'user % is not a member of group %', NEW.shared_by, NEW.group_id
            USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION app.check_group_course_share() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM app.course_members
         WHERE course_id = NEW.course_id AND user_id = NEW.shared_by
    ) THEN
        RAISE EXCEPTION 'user % cannot share course %', NEW.shared_by, NEW.course_id
            USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_group_courses_member ON app.group_courses;
CREATE TRIGGER trg_group_courses_member
    BEFORE INSERT OR UPDATE ON app.group_courses
    FOR EACH ROW EXECUTE FUNCTION app.check_group_share();

DROP TRIGGER IF EXISTS trg_group_courses_access ON app.group_courses;
CREATE TRIGGER trg_group_courses_access
    BEFORE INSERT OR UPDATE ON app.group_courses
    FOR EACH ROW EXECUTE FUNCTION app.check_group_course_share();

DROP TRIGGER IF EXISTS trg_group_conversations_member ON app.group_conversations;
CREATE TRIGGER trg_group_conversations_member
    BEFORE INSERT OR UPDATE ON app.group_conversations
    FOR EACH ROW EXECUTE FUNCTION app.check_group_share();

DROP TRIGGER IF EXISTS trg_group_knowledge_points_member ON app.group_knowledge_points;
CREATE TRIGGER trg_group_knowledge_points_member
    BEFORE INSERT OR UPDATE ON app.group_knowledge_points
    FOR EACH ROW EXECUTE FUNCTION app.check_group_share();

-- ---------------------------------------------------------------------------
-- 4. 知识点与会话的关联
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS app.conversation_knowledge_points (
    conversation_id    bigint      NOT NULL REFERENCES app.conversations(id) ON DELETE CASCADE,
    knowledge_point_id bigint      NOT NULL REFERENCES app.knowledge_points(id) ON DELETE CASCADE,
    origin             varchar(10) NOT NULL DEFAULT 'manual',
    confidence         numeric(3, 2),
    created_by         bigint      REFERENCES app.users(id) ON DELETE SET NULL,
    created_at         timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (conversation_id, knowledge_point_id),
    CONSTRAINT conversation_knowledge_points_origin_check
        CHECK (origin IN ('manual', 'llm')),
    CONSTRAINT conversation_knowledge_points_confidence_check
        CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1)
);
CREATE INDEX IF NOT EXISTS conversation_knowledge_points_kp_idx
    ON app.conversation_knowledge_points (knowledge_point_id);

-- 会话与知识点必须属于同一门课程
CREATE OR REPLACE FUNCTION app.check_conversation_knowledge_point() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_course bigint;
    v_kp_course bigint;
BEGIN
    SELECT course_id INTO v_course FROM app.conversations WHERE id = NEW.conversation_id;
    SELECT course_id INTO v_kp_course FROM app.knowledge_points WHERE id = NEW.knowledge_point_id;
    IF v_course IS NULL OR v_kp_course IS NULL OR v_course <> v_kp_course THEN
        RAISE EXCEPTION 'knowledge point % does not belong to conversation % course',
            NEW.knowledge_point_id, NEW.conversation_id USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_conversation_knowledge_points_course ON app.conversation_knowledge_points;
CREATE TRIGGER trg_conversation_knowledge_points_course
    BEFORE INSERT OR UPDATE ON app.conversation_knowledge_points
    FOR EACH ROW EXECUTE FUNCTION app.check_conversation_knowledge_point();

-- ---------------------------------------------------------------------------
-- 5. 回填：把旧的 knowledge_point 标签迁移成课程级知识点
-- ---------------------------------------------------------------------------
INSERT INTO app.knowledge_points (course_id, name, origin, created_by)
SELECT DISTINCT v.course_id, btrim(t.name), 'manual', t.owner_id
  FROM app.tags t
  JOIN app.conversation_tags ct ON ct.tag_id = t.id
  JOIN app.conversations v ON v.id = ct.conversation_id
 WHERE t.kind = 'knowledge_point'
   AND v.course_id IS NOT NULL
   AND length(btrim(t.name)) > 0
ON CONFLICT DO NOTHING;

-- 掌握度 / 答题记录里出现过的标签也要有对应知识点（可能被用作 topic）
INSERT INTO app.knowledge_points (course_id, name, origin, created_by)
SELECT DISTINCT km.course_id, btrim(t.name), 'manual', t.owner_id
  FROM app.knowledge_mastery km
  JOIN app.tags t ON t.id = km.tag_id
 WHERE length(btrim(t.name)) > 0
ON CONFLICT DO NOTHING;

INSERT INTO app.knowledge_points (course_id, name, origin, created_by)
SELECT DISTINCT qa.course_id, btrim(t.name), 'manual', t.owner_id
  FROM app.quiz_attempts qa
  JOIN app.tags t ON t.id = qa.tag_id
 WHERE length(btrim(t.name)) > 0
ON CONFLICT DO NOTHING;

INSERT INTO app.conversation_knowledge_points
    (conversation_id, knowledge_point_id, origin, created_by)
SELECT ct.conversation_id, kp.id, 'manual', t.owner_id
  FROM app.conversation_tags ct
  JOIN app.tags t ON t.id = ct.tag_id
  JOIN app.conversations v ON v.id = ct.conversation_id
  JOIN app.knowledge_points kp
    ON kp.course_id = v.course_id
   AND lower(btrim(kp.name)) = lower(btrim(t.name))
 WHERE v.course_id IS NOT NULL
   AND t.kind = 'knowledge_point'
ON CONFLICT DO NOTHING;

-- ---------------------------------------------------------------------------
-- 6. 可见性函数：应用层与 t2s 视图共用同一份规则
-- ---------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION app.is_group_member(p_group_id bigint, p_user_id bigint)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = app, pg_temp AS $$
    SELECT EXISTS (
        SELECT 1 FROM app.group_members gm
         WHERE gm.group_id = p_group_id AND gm.user_id = p_user_id
    )
$$;

-- 课程可见：课程成员，或课程被共享到该用户所在的群组
CREATE OR REPLACE FUNCTION app.can_read_course(p_course_id bigint, p_user_id bigint)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = app, pg_temp AS $$
    SELECT EXISTS (
        SELECT 1 FROM app.course_members cm
         WHERE cm.course_id = p_course_id AND cm.user_id = p_user_id
    )
    OR EXISTS (
        SELECT 1 FROM app.group_courses gc
          JOIN app.group_members gm ON gm.group_id = gc.group_id
         WHERE gc.course_id = p_course_id AND gm.user_id = p_user_id
    )
$$;

-- 会话可见：本人来源 / 可读课程 / 直接共享到所在群组
CREATE OR REPLACE FUNCTION app.can_read_conversation(p_conversation_id bigint, p_user_id bigint)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = app, pg_temp AS $$
    SELECT EXISTS (
        SELECT 1
          FROM app.conversations c
          JOIN app.sources s ON s.id = c.source_id
         WHERE c.id = p_conversation_id
           AND (
                s.owner_id = p_user_id
                OR (c.course_id IS NOT NULL
                    AND app.can_read_course(c.course_id, p_user_id))
                OR EXISTS (
                    SELECT 1 FROM app.group_conversations gc
                      JOIN app.group_members gm ON gm.group_id = gc.group_id
                     WHERE gc.conversation_id = c.id AND gm.user_id = p_user_id
                )
           )
    )
$$;

-- 知识点可见：所属课程可读，或知识点被共享到所在群组
CREATE OR REPLACE FUNCTION app.can_read_knowledge_point(p_kp_id bigint, p_user_id bigint)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = app, pg_temp AS $$
    SELECT EXISTS (
        SELECT 1 FROM app.knowledge_points kp
         WHERE kp.id = p_kp_id AND app.can_read_course(kp.course_id, p_user_id)
    )
    OR EXISTS (
        SELECT 1 FROM app.group_knowledge_points gkp
          JOIN app.group_members gm ON gm.group_id = gkp.group_id
         WHERE gkp.knowledge_point_id = p_kp_id AND gm.user_id = p_user_id
    )
$$;

-- ---------------------------------------------------------------------------
-- 7. 掌握度改用 knowledge_point_id
--    旧视图依赖 tag_id，先移除，迁移末尾用新定义重建
-- ---------------------------------------------------------------------------
DROP VIEW IF EXISTS t2s.v_my_knowledge_mastery;

ALTER TABLE app.knowledge_mastery
    ADD COLUMN IF NOT EXISTS knowledge_point_id bigint
        REFERENCES app.knowledge_points(id) ON DELETE CASCADE;

UPDATE app.knowledge_mastery km
   SET knowledge_point_id = kp.id
  FROM app.tags t, app.knowledge_points kp
 WHERE t.id = km.tag_id
   AND kp.course_id = km.course_id
   AND lower(btrim(kp.name)) = lower(btrim(t.name))
   AND km.knowledge_point_id IS NULL;

-- 理论上不会有映射不到的记录；如果有，保留但让迁移失败，避免静默丢数据
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM app.knowledge_mastery WHERE knowledge_point_id IS NULL) THEN
        RAISE EXCEPTION 'knowledge_mastery 存在无法映射到知识点的记录，请先人工处理';
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION app.check_mastery_access() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM app.knowledge_points kp
         WHERE kp.id = NEW.knowledge_point_id AND kp.course_id = NEW.course_id
    ) THEN
        RAISE EXCEPTION 'knowledge point % is not in course %',
            NEW.knowledge_point_id, NEW.course_id USING ERRCODE = '23514';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM app.course_members
         WHERE course_id = NEW.course_id AND user_id = NEW.user_id
    ) THEN
        RAISE EXCEPTION 'user % is not a member of course %', NEW.user_id, NEW.course_id
            USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_knowledge_mastery_access ON app.knowledge_mastery;
CREATE TRIGGER trg_knowledge_mastery_access
    BEFORE INSERT OR UPDATE OF user_id, course_id, knowledge_point_id
    ON app.knowledge_mastery
    FOR EACH ROW EXECUTE FUNCTION app.check_mastery_access();

ALTER TABLE app.knowledge_mastery
    ALTER COLUMN knowledge_point_id SET NOT NULL;

ALTER TABLE app.knowledge_mastery
    DROP CONSTRAINT IF EXISTS knowledge_mastery_unique;
ALTER TABLE app.knowledge_mastery
    DROP CONSTRAINT IF EXISTS knowledge_mastery_unique_legacy;
DROP INDEX IF EXISTS app.knowledge_mastery_tag_idx;
DROP INDEX IF EXISTS app.knowledge_mastery_unique;
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conname = 'knowledge_mastery_unique'
           AND conrelid = 'app.knowledge_mastery'::regclass
    ) THEN
        ALTER TABLE app.knowledge_mastery
            ADD CONSTRAINT knowledge_mastery_unique
            UNIQUE (user_id, course_id, knowledge_point_id);
    END IF;
END;
$$;
CREATE INDEX IF NOT EXISTS knowledge_mastery_kp_idx
    ON app.knowledge_mastery (knowledge_point_id);

ALTER TABLE app.knowledge_mastery DROP COLUMN IF EXISTS tag_id;
DROP INDEX IF EXISTS app.knowledge_mastery_tag_idx;

-- ---------------------------------------------------------------------------
-- 8. 答题记录改用 knowledge_point_id
-- ---------------------------------------------------------------------------
ALTER TABLE app.quiz_attempts
    ADD COLUMN IF NOT EXISTS knowledge_point_id bigint
        REFERENCES app.knowledge_points(id) ON DELETE CASCADE;

UPDATE app.quiz_attempts qa
   SET knowledge_point_id = kp.id
  FROM app.tags t, app.knowledge_points kp
 WHERE t.id = qa.tag_id
   AND kp.course_id = qa.course_id
   AND lower(btrim(kp.name)) = lower(btrim(t.name))
   AND qa.knowledge_point_id IS NULL;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM app.quiz_attempts WHERE knowledge_point_id IS NULL) THEN
        RAISE EXCEPTION 'quiz_attempts 存在无法映射到知识点的记录，请先人工处理';
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION app.check_quiz_attempt_access() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_owner      bigint;
    v_course_id  bigint;
    v_mode       text;
    v_message_cv bigint;
BEGIN
    SELECT s.owner_id, c.course_id, c.mode
      INTO v_owner, v_course_id, v_mode
      FROM app.conversations c
      JOIN app.sources s ON s.id = c.source_id
     WHERE c.id = NEW.conversation_id;

    IF v_owner IS NULL OR v_owner <> NEW.user_id THEN
        RAISE EXCEPTION 'quiz conversation % is not owned by user %',
            NEW.conversation_id, NEW.user_id USING ERRCODE = '42501';
    END IF;
    IF v_course_id IS DISTINCT FROM NEW.course_id THEN
        RAISE EXCEPTION 'quiz conversation % does not belong to course %',
            NEW.conversation_id, NEW.course_id USING ERRCODE = '23514';
    END IF;
    IF v_mode <> 'quiz' THEN
        RAISE EXCEPTION 'conversation % is not a quiz conversation', NEW.conversation_id
            USING ERRCODE = '23514';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM app.knowledge_points kp
         WHERE kp.id = NEW.knowledge_point_id AND kp.course_id = NEW.course_id
    ) THEN
        RAISE EXCEPTION 'knowledge point % is not in course %',
            NEW.knowledge_point_id, NEW.course_id USING ERRCODE = '23514';
    END IF;

    SELECT conversation_id INTO v_message_cv
      FROM app.messages WHERE id = NEW.question_message_id;
    IF v_message_cv IS DISTINCT FROM NEW.conversation_id THEN
        RAISE EXCEPTION 'question message % is not in conversation %',
            NEW.question_message_id, NEW.conversation_id USING ERRCODE = '23514';
    END IF;

    IF NEW.answer_message_id IS NOT NULL THEN
        SELECT conversation_id INTO v_message_cv
          FROM app.messages WHERE id = NEW.answer_message_id;
        IF v_message_cv IS DISTINCT FROM NEW.conversation_id THEN
            RAISE EXCEPTION 'answer message % is not in conversation %',
                NEW.answer_message_id, NEW.conversation_id USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_quiz_attempts_access ON app.quiz_attempts;
CREATE TRIGGER trg_quiz_attempts_access
    BEFORE INSERT OR UPDATE OF user_id, course_id, knowledge_point_id, conversation_id,
        question_message_id, answer_message_id
    ON app.quiz_attempts
    FOR EACH ROW EXECUTE FUNCTION app.check_quiz_attempt_access();

CREATE OR REPLACE FUNCTION app.apply_mastery_from_attempt() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.score IS NULL THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.score IS NOT DISTINCT FROM NEW.score THEN
        RETURN NEW;
    END IF;

    INSERT INTO app.knowledge_mastery
        (user_id, course_id, knowledge_point_id, score, last_score, sample_count, updated_at)
    VALUES
        (NEW.user_id, NEW.course_id, NEW.knowledge_point_id, NEW.score, NEW.score, 1, now())
    ON CONFLICT (user_id, course_id, knowledge_point_id) DO UPDATE
       SET score = (
               GREATEST(
                   1,
                   LEAST(
                       10,
                       round(0.6 * app.knowledge_mastery.score + 0.4 * EXCLUDED.score)
                   )
               )
           )::smallint,
           last_score = EXCLUDED.last_score,
           sample_count = app.knowledge_mastery.sample_count + 1,
           updated_at = now();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_quiz_attempts_mastery ON app.quiz_attempts;
CREATE TRIGGER trg_quiz_attempts_mastery
    AFTER INSERT OR UPDATE OF score ON app.quiz_attempts
    FOR EACH ROW EXECUTE FUNCTION app.apply_mastery_from_attempt();

ALTER TABLE app.quiz_attempts
    ALTER COLUMN knowledge_point_id SET NOT NULL;

DROP INDEX IF EXISTS app.quiz_attempts_course_tag_idx;
CREATE INDEX IF NOT EXISTS quiz_attempts_course_kp_idx
    ON app.quiz_attempts (course_id, knowledge_point_id, created_at DESC);

ALTER TABLE app.quiz_attempts DROP COLUMN IF EXISTS tag_id;

-- 用新的知识点口径重建掌握度视图（views.sql 会再应用一次同样的定义）
CREATE OR REPLACE VIEW t2s.v_my_knowledge_mastery WITH (security_barrier = true) AS
WITH me AS (
    SELECT nullif(current_setting('app.user_id', true), '')::bigint AS uid
)
SELECT km.id AS mastery_id,
       km.course_id,
       co.code AS course_code,
       co.name AS course_name,
       km.knowledge_point_id,
       kp.name AS knowledge_point,
       kp.origin AS knowledge_point_origin,
       km.score,
       km.last_score,
       km.sample_count,
       km.updated_at
FROM app.knowledge_mastery km
JOIN app.courses co ON co.id = km.course_id
JOIN app.knowledge_points kp ON kp.id = km.knowledge_point_id
CROSS JOIN me
WHERE km.user_id = me.uid
  AND app.can_read_course(km.course_id, me.uid);

-- ---------------------------------------------------------------------------
-- 9. 批注：群组讨论（group_id + parent_id）
-- ---------------------------------------------------------------------------
ALTER TABLE app.annotations
    ADD COLUMN IF NOT EXISTS group_id bigint
        REFERENCES app.study_groups(id) ON DELETE CASCADE;
ALTER TABLE app.annotations
    ADD COLUMN IF NOT EXISTS parent_id bigint
        REFERENCES app.annotations(id) ON DELETE CASCADE;

CREATE INDEX IF NOT EXISTS annotations_group_idx
    ON app.annotations (group_id, created_at DESC);
CREATE INDEX IF NOT EXISTS annotations_parent_idx
    ON app.annotations (parent_id);

CREATE OR REPLACE FUNCTION app.check_annotation_group() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_course    bigint;
    v_owner_id  bigint;
    v_parent    app.annotations%ROWTYPE;
BEGIN
    IF NEW.parent_id IS NOT NULL THEN
        SELECT * INTO v_parent FROM app.annotations WHERE id = NEW.parent_id;
        IF v_parent.id IS NULL THEN
            RAISE EXCEPTION 'parent annotation % is missing', NEW.parent_id
                USING ERRCODE = '23503';
        END IF;
        IF v_parent.message_id <> NEW.message_id THEN
            RAISE EXCEPTION 'reply must target the same message'
                USING ERRCODE = '23514';
        END IF;
        IF v_parent.group_id IS NULL AND v_parent.user_id <> NEW.user_id THEN
            RAISE EXCEPTION 'cannot reply to another user''s private annotation'
                USING ERRCODE = '42501';
        END IF;
        IF v_parent.group_id IS NOT NULL AND v_parent.group_id <> NEW.group_id THEN
            RAISE EXCEPTION 'reply must stay in the same group'
                USING ERRCODE = '23514';
        END IF;
    END IF;

    IF NEW.group_id IS NULL THEN
        RETURN NEW;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM app.group_members
         WHERE group_id = NEW.group_id AND user_id = NEW.user_id
    ) THEN
        RAISE EXCEPTION 'user % is not a member of group %', NEW.user_id, NEW.group_id
            USING ERRCODE = '42501';
    END IF;

    SELECT c.course_id INTO v_course
      FROM app.messages m
      JOIN app.conversations c ON c.id = m.conversation_id
     WHERE m.id = NEW.message_id;

    IF NOT EXISTS (
        SELECT 1 FROM app.group_conversations
         WHERE group_id = NEW.group_id
           AND conversation_id = (SELECT conversation_id FROM app.messages WHERE id = NEW.message_id)
    ) AND NOT (
        v_course IS NOT NULL AND EXISTS (
            SELECT 1 FROM app.group_courses
             WHERE group_id = NEW.group_id AND course_id = v_course
        )
    ) THEN
        RAISE EXCEPTION 'conversation of message % is not shared with group %',
            NEW.message_id, NEW.group_id USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_annotations_group ON app.annotations;
CREATE TRIGGER trg_annotations_group
    BEFORE INSERT OR UPDATE OF group_id, parent_id, message_id
    ON app.annotations
    FOR EACH ROW EXECUTE FUNCTION app.check_annotation_group();

-- 批注门槛放宽为“能读就能写自己的笔记”（群组共享内容为只读 + 可批注）；
-- 组内讨论由上面的 check_annotation_group 校验群成员与共享范围。
CREATE OR REPLACE FUNCTION app.check_annotation_access() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_conversation bigint;
BEGIN
    SELECT c.id INTO v_conversation
      FROM app.messages m
      JOIN app.conversations c ON c.id = m.conversation_id
     WHERE m.id = NEW.message_id;

    IF v_conversation IS NULL THEN
        RAISE EXCEPTION 'message % does not exist', NEW.message_id
            USING ERRCODE = '23503';
    END IF;

    IF NEW.group_id IS NOT NULL THEN
        RETURN NEW;
    END IF;

    IF app.can_read_conversation(v_conversation, NEW.user_id) THEN
        RETURN NEW;
    END IF;

    RAISE EXCEPTION 'user % cannot annotate message %', NEW.user_id, NEW.message_id
        USING ERRCODE = '42501';
END;
$$;

DROP TRIGGER IF EXISTS trg_annotations_access ON app.annotations;
CREATE TRIGGER trg_annotations_access
    BEFORE INSERT OR UPDATE OF message_id, user_id ON app.annotations
    FOR EACH ROW EXECUTE FUNCTION app.check_annotation_access();

-- ---------------------------------------------------------------------------
-- 10. 授权：roles.sql 会统一重授；这里保证已有库升级后也能立即使用
-- ---------------------------------------------------------------------------
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ls_app') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON
            app.study_groups, app.group_members, app.group_courses,
            app.group_conversations, app.group_knowledge_points,
            app.knowledge_points, app.conversation_knowledge_points
            TO ls_app;
        GRANT USAGE, SELECT ON SEQUENCE
            app.study_groups_id_seq, app.knowledge_points_id_seq
            TO ls_app;
        GRANT EXECUTE ON FUNCTION
            app.create_group_leader(),
            app.protect_group_leader(),
            app.check_group_share(),
            app.check_group_course_share(),
            app.check_conversation_knowledge_point(),
            app.check_mastery_access(),
            app.check_quiz_attempt_access(),
            app.apply_mastery_from_attempt(),
            app.check_annotation_group(),
            app.is_group_member(bigint, bigint),
            app.can_read_course(bigint, bigint),
            app.can_read_conversation(bigint, bigint),
            app.can_read_knowledge_point(bigint, bigint)
            TO ls_app;
    END IF;
END;
$$;
