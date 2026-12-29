export type AvatarMood = 'warm' | 'curious' | 'thoughtful' | 'playful';
export type AvatarGesture = 'idle' | 'wave' | 'think' | 'nod';

export interface Trait {
  name: string;
  value: number;
}

export interface MemoryNote {
  id: string;
  text: string;
}

export interface PersonalityProfile {
  id: string;
  name: string;
  firstName: string;
  initials: string;
  role: string;
  location: string;
  bio: string;
  pronouns: string;
  tone: string;
  traits: Trait[];
  interests: string[];
  facts: MemoryNote[];
  greeting: string;
  isSample: boolean;
  sourceName: string;
  avatar: {
    shirt: string;
    hair: string;
    skin: string;
    accent: string;
  };
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  text: string;
}

export const samplePersonData = `My name is Aarav Mehta. I am a product designer based in Bengaluru, India.
I am curious about how people use technology and I love turning complicated problems into simple, human experiences.
I am warm and thoughtful, and I care about making digital products feel more human.
I enjoy cycling around Bengaluru when I need to clear my head, drinking filter coffee, reading design books, and learning about new technology.
I believe the best interfaces feel almost invisible. I always carry a notebook and I am always learning something new.`;

const palettes = [
  { shirt: '#8b8cf5', hair: '#211d2c', skin: '#d99a78', accent: '#c4f58a' },
  { shirt: '#e69b83', hair: '#2d211e', skin: '#b97858', accent: '#f5cf82' },
  { shirt: '#63b8ad', hair: '#171c25', skin: '#e0aa88', accent: '#b9a7ff' },
  { shirt: '#d6a0c7', hair: '#302331', skin: '#9e624b', accent: '#f5b77c' },
];

export function createSampleProfile(): PersonalityProfile {
  return {
    id: 'sample-aarav',
    name: 'Aarav Mehta',
    firstName: 'Aarav',
    initials: 'AM',
    role: 'Product designer',
    location: 'Bengaluru, India',
    bio: 'A curious product designer who loves turning complex problems into simple, human experiences.',
    pronouns: 'they',
    tone: 'Warm and curious',
    traits: [
      { name: 'Curious', value: 92 },
      { name: 'Warm', value: 84 },
      { name: 'Thoughtful', value: 78 },
      { name: 'Playful', value: 68 },
    ],
    interests: ['Design', 'Technology', 'Filter coffee', 'Cycling', 'Books'],
    facts: [
      { id: 'sample-fact-1', text: 'I believe the best interfaces feel almost invisible.' },
      { id: 'sample-fact-2', text: 'I always carry a notebook and I am always learning something new.' },
      { id: 'sample-fact-3', text: 'I enjoy cycling around Bengaluru when I need to clear my head.' },
      { id: 'sample-fact-4', text: 'I love turning complicated problems into simple, human experiences.' },
    ],
    greeting: 'Hey! I’m Aarav. What’s on your mind today?',
    isSample: true,
    sourceName: 'Sample personality',
    avatar: palettes[0],
  };
}

function titleCase(value: string) {
  return value
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ');
}

function initialsFor(name: string) {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => word.charAt(0).toUpperCase())
    .join('') || 'YOU';
}

function includesAny(text: string, words: string[]) {
  return words.some((word) => text.includes(word));
}

function traitValue(text: string, words: string[], fallback: number) {
  const hits = words.reduce((total, word) => total + (text.includes(word) ? 1 : 0), 0);
  return Math.min(96, Math.max(45, fallback + hits * 7));
}

/**
 * A deliberately small, local extraction engine for the prototype.
 * It turns supplied text into editable-looking personality signals without
 * sending the person's data anywhere. A production version can replace this
 * function with an authenticated model API.
 */
export function analyzePersonality(rawText: string, sourceName = 'Imported notes'): PersonalityProfile {
  const cleaned = rawText.replace(/\r/g, '').trim();
  const lower = cleaned.toLowerCase();
  const namePrefix = cleaned.match(/\b(?:my name is|name\s*:)\s*/i);
  const nameMatch = namePrefix
    ? cleaned.slice((namePrefix.index ?? 0) + namePrefix[0].length).match(/^([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})/)
    : null;
  const fileName = sourceName.replace(/\.[^.]+$/, '').replace(/[-_]+/g, ' ');
  const name = nameMatch?.[1] ? titleCase(nameMatch[1]) : titleCase(fileName) || 'Your twin';
  const firstName = name.split(/\s+/)[0] || 'there';

  const rolePatterns = [
    'product designer', 'product manager', 'software engineer', 'developer', 'designer',
    'researcher', 'writer', 'teacher', 'student', 'founder', 'engineer', 'artist',
    'marketing', 'data scientist', 'consultant', 'photographer',
  ];
  const role = rolePatterns.find((pattern) => lower.includes(pattern)) || 'curious human';
  const locationPatterns = [
    'bengaluru', 'bangalore', 'mumbai', 'delhi', 'hyderabad', 'pune', 'chennai',
    'kolkata', 'ahmedabad', 'jaipur', 'london', 'san francisco', 'new york',
  ];
  const knownLocation = locationPatterns.find((pattern) => lower.includes(pattern));
  const locationMatch = cleaned.match(/(?:based in|from)\s+([A-Z][A-Za-z]+(?:,\s*[A-Z][A-Za-z]+)?)/);
  const location = knownLocation === 'bengaluru' || knownLocation === 'bangalore'
    ? 'Bengaluru, India'
    : knownLocation
      ? titleCase(knownLocation)
      : locationMatch?.[1]
        ? titleCase(locationMatch[1])
        : 'somewhere on Earth';

  const interestDictionary: Record<string, string[]> = {
    Design: ['design', 'interface', 'ux', 'ui', 'typography'],
    Technology: ['technology', 'tech', 'ai', 'software', 'code', 'programming', 'startup'],
    'Filter coffee': ['coffee', 'filter coffee', 'espresso', 'cafe'],
    Cycling: ['cycling', 'cycle', 'bike', 'riding'],
    Books: ['books', 'reading', 'read', 'novel', 'library'],
    Music: ['music', 'guitar', 'piano', 'song', 'playlist'],
    Travel: ['travel', 'traveling', 'travelling', 'adventure', 'wander'],
    Fitness: ['fitness', 'running', 'yoga', 'gym', 'workout'],
    Photography: ['photography', 'photo', 'camera', 'lens'],
    Food: ['food', 'cooking', 'cook', 'restaurant', 'recipe'],
  };
  const interests = Object.entries(interestDictionary)
    .filter(([, words]) => includesAny(lower, words))
    .map(([interest]) => interest)
    .slice(0, 5);
  if (interests.length === 0) interests.push('Learning', 'People', 'New ideas');

  const facts = cleaned
    .split(/[.!?]+|\n+/)
    .map((sentence) => sentence.replace(/\s+/g, ' ').trim())
    .filter((sentence) => sentence.length > 28 && sentence.length < 220)
    .filter((sentence) => !sentence.toLowerCase().startsWith('my name is'))
    .slice(0, 4)
    .map((text, index) => ({ id: `imported-${Date.now()}-${index}`, text }));

  const bio = facts[0]?.text || cleaned.split(/[.!?]+|\n+/)[0]?.trim() || 'A new personality, ready to meet you.';
  const traits = [
    { name: 'Curious', value: traitValue(lower, ['curious', 'learn', 'question', 'explore', 'interest'], 62) },
    { name: 'Warm', value: traitValue(lower, ['warm', 'kind', 'friend', 'family', 'care', 'help'], 72) },
    { name: 'Thoughtful', value: traitValue(lower, ['thoughtful', 'think', 'reflect', 'deep', 'consider'], 66) },
    { name: 'Playful', value: traitValue(lower, ['playful', 'fun', 'humor', 'joke', 'energy', 'excited'], 58) },
  ];

  const tone = includesAny(lower, ['warm', 'kind', 'friendly', 'care'])
    ? 'Warm and caring'
    : includesAny(lower, ['direct', 'honest', 'blunt'])
      ? 'Direct and honest'
      : includesAny(lower, ['playful', 'fun', 'joke', 'humor'])
        ? 'Playful and bright'
        : 'Thoughtful and curious';
  const palette = palettes[[...cleaned].reduce((sum, char) => sum + char.charCodeAt(0), 0) % palettes.length];

  return {
    id: `profile-${Date.now()}`,
    name,
    firstName,
    initials: initialsFor(name),
    role: titleCase(role),
    location: titleCase(location),
    bio,
    pronouns: 'they',
    tone,
    traits,
    interests,
    facts: facts.length ? facts : [{ id: `imported-${Date.now()}-bio`, text: bio }],
    greeting: `Hi, I’m ${firstName}. Nice to meet you — what would you like to talk about?`,
    isSample: false,
    sourceName,
    avatar: palette,
  };
}

export function getPersonalityReply(input: string, profile: PersonalityProfile, messageCount = 0): string {
  const question = input.toLowerCase().trim();
  const firstName = profile.firstName;
  const fact = profile.facts[messageCount % Math.max(profile.facts.length, 1)]?.text || profile.bio;
  const interests = profile.interests.slice(0, 3).join(', ');

  if (/^(hi|hey|hello|good morning|good afternoon|good evening)\b/.test(question)) {
    return `Hey! It’s good to see you. How’s your day going?`;
  }
  if (question.includes('who are you') || question.includes('tell me about yourself') || question.includes('introduce yourself')) {
    return `I’m ${profile.name}, a ${profile.role.toLowerCase()} based in ${profile.location}. ${profile.bio}`;
  }
  if (question.includes('what do you do') || question.includes('your job') || question.includes('your work')) {
    return `I’m a ${profile.role.toLowerCase()}. ${fact}`;
  }
  if (question.includes('interested') || question.includes('hobbies') || question.includes('like to do') || question.includes('into')) {
    return `I’ve been getting into ${interests}. ${fact}`;
  }
  if (question.includes('how are you') || question.includes('how are you doing')) {
    return `I’m doing well, thanks for asking. I’m always up for a good conversation — how about you?`;
  }
  if (question.includes('what can you do') || question.includes('how can you help')) {
    return `We can talk about whatever’s on your mind. I can share a little about my interests, my work, or just hear your story.`;
  }
  if (question.includes('favorite') || question.includes('favourite')) {
    return `One of my favorites is ${profile.interests[0] || 'learning something new'}. ${fact}`;
  }
  if (question.includes('thank')) {
    return `Anytime. I’m happy we got to chat.`;
  }
  if (question.includes('bye') || question.includes('good night')) {
    return `Take care — it was nice talking with you. Come back and say hello anytime.`;
  }
  if (question.includes('how do you feel') || question.includes('how do you feel about')) {
    return `I’d say curious and a little thoughtful. ${fact}`;
  }
  if (question.includes('?')) {
    return `That’s an interesting question. ${fact} I’d love to hear what you think about it too.`;
  }

  const openers = [
    'I like that — tell me more.',
    'That’s interesting. I’d be curious to hear more about it.',
    'I hear you. What made you think of that?',
    'That gives me something to think about.',
  ];
  return `${openers[messageCount % openers.length]} ${fact}`;
}
